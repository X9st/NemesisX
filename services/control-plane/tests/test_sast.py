"""Tests for Tree-sitter SAST extraction, OOM limits and ingestion."""

from __future__ import annotations

import uuid
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import AssetSource, CheckpointNodeType, EngagementStatus
from app.domain.models.asset import Asset
from app.domain.models.engagement import CheckpointNode, Engagement
from app.sast.engine import (
    IGNORED_DIRECTORIES,
    SASTScanner,
    ingest_scan_result,
    inject_sast_hypotheses,
)
from app.sast.extractors import EXTENSION_LANGUAGE
from tests.helpers import create_workspace, register

SAMPLE_FILES: dict[str, str] = {
    "app/users.py": """
        from fastapi import FastAPI, Depends
        import os, requests

        app = FastAPI()

        def require_auth():
            return True

        @app.get("/api/v1/users/{uid}")
        def get_user(uid: str, user=Depends(require_auth)):
            cursor.execute("SELECT * FROM users WHERE id = " + uid)
            return requests.get(uid)

        @app.post("/api/v1/admin/reset")
        def reset_user(request):
            os.system("rm -rf " + request.args["path"])
            return {"ok": True}
    """,
    "svc/orders.go": """
        package main

        import "github.com/gin-gonic/gin"

        func register(r *gin.Engine) {
            r.GET("/api/v1/orders/:id", authMiddleware(), getOrder)
            r.POST("/api/v1/orders/reset", resetOrders)
        }

        func getOrder(c *gin.Context) {
            db.Exec("SELECT * FROM orders WHERE id = " + c.Param("id"))
            exec.Command("sh", "-c", c.Param("cmd"))
        }
    """,
    "src/UserController.java": """
        @RestController
        @RequestMapping("/api/v1")
        public class UserController {
            @PreAuthorize("hasRole('ADMIN')")
            @GetMapping("/users/{id}")
            public User getUser(@PathVariable String id) {
                return jdbc.queryForObject("SELECT * FROM users WHERE id=" + id, User.class);
            }

            @PostMapping("/debug/exec")
            public String exec(@RequestParam String cmd) {
                return Runtime.getRuntime().exec(cmd).toString();
            }
        }
    """,
    "web/orders.ts": """
        import express from "express";
        const app = express();

        app.get("/api/v1/orders/:id", requireAuth, (req, res) => {
          db.query("SELECT * FROM orders WHERE id = " + req.params.id);
          fetch(req.query.url);
          res.json({});
        });

        app.post("/api/v1/orders/bulk", (req, res) => {
          res.json({});
        });
    """,
}


def _write_repo(root: Path, files: dict[str, str]) -> None:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [line[8:] if line.startswith("        ") else line for line in content.splitlines()]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def test_scan_extracts_routes_sinks_across_four_languages(tmp_path: Path) -> None:
    _write_repo(tmp_path, SAMPLE_FILES)
    scanner = SASTScanner()
    result = await scanner.scan_repository(tmp_path)

    assert result.files_scanned == 4
    assert result.timed_out is False

    route_index = {
        (route.file_path, route.http_method, route.route_path): route.requires_auth
        for route in result.routes
    }
    expected_routes = {
        ("app/users.py", "GET", "/api/v1/users/{uid}"): True,
        ("app/users.py", "POST", "/api/v1/admin/reset"): False,
        ("svc/orders.go", "GET", "/api/v1/orders/:id"): True,
        ("svc/orders.go", "POST", "/api/v1/orders/reset"): False,
        ("src/UserController.java", "GET", "/api/v1/users/{id}"): True,
        ("src/UserController.java", "POST", "/api/v1/debug/exec"): False,
        ("web/orders.ts", "GET", "/api/v1/orders/:id"): True,
        ("web/orders.ts", "POST", "/api/v1/orders/bulk"): False,
    }
    for key, requires_auth in expected_routes.items():
        assert key in route_index, f"missing route {key}; got {sorted(route_index)}"
        assert route_index[key] is requires_auth

    by_file: dict[str, set[str]] = {}
    for hypothesis in result.hypotheses:
        by_file.setdefault(hypothesis.file_path, set()).add(hypothesis.category)

    assert {"SQLI_SINK", "SSRF_SINK", "CMD_EXEC", "MISSING_AUTH", "HIDDEN_ROUTE"} <= by_file[
        "app/users.py"
    ]
    assert {"SQLI_SINK", "CMD_EXEC", "MISSING_AUTH"} <= by_file["svc/orders.go"]
    assert {"SQLI_SINK", "CMD_EXEC", "MISSING_AUTH", "HIDDEN_ROUTE"} <= by_file[
        "src/UserController.java"
    ]
    assert {"SQLI_SINK", "SSRF_SINK", "MISSING_AUTH"} <= by_file["web/orders.ts"]

    # Sinks inside route handlers inherit route context.
    python_sqli = [
        h for h in result.hypotheses if h.file_path == "app/users.py" and h.category == "SQLI_SINK"
    ]
    assert python_sqli and python_sqli[0].route_path == "/api/v1/users/{uid}"
    assert python_sqli[0].http_method == "GET"
    assert python_sqli[0].confidence == "HIGH"
    assert "SELECT" in python_sqli[0].code_snippet
    assert python_sqli[0].verification_hint

    missing_auth = [
        h
        for h in result.hypotheses
        if h.file_path == "app/users.py" and h.category == "MISSING_AUTH"
    ]
    assert missing_auth[0].http_method == "POST"
    assert missing_auth[0].route_path == "/api/v1/admin/reset"
    assert missing_auth[0].confidence == "HIGH"


async def test_scan_oom_guards_ignore_dirs_oversize_binary_and_timeout(tmp_path: Path) -> None:
    _write_repo(
        tmp_path,
        {
            "node_modules/ignored.ts": SAMPLE_FILES["web/orders.ts"],
            "vendor/ignored.go": SAMPLE_FILES["svc/orders.go"],
            "build/ignored.js": 'app.get("/x", () => {});',
            "__pycache__/ignored.py": "@app.get('/x')\ndef x(): pass\n",
            "valid.py": "@app.get('/ok')\ndef ok():\n    return 1\n",
            "binary.py": "\x00\x01\x02\x03binary",
        },
    )
    (tmp_path / "huge.py").write_text("x = 1\n" * 40, encoding="utf-8")

    scanner = SASTScanner(max_file_bytes=100)
    result = scanner.scan(tmp_path)
    scanned_files = {route.file_path for route in result.routes}
    assert "node_modules/ignored.ts" not in scanned_files
    assert "vendor/ignored.go" not in scanned_files
    assert "build/ignored.js" not in scanned_files
    assert "__pycache__/ignored.py" not in scanned_files
    assert "valid.py" in scanned_files
    assert "huge.py" not in scanned_files
    assert result.files_scanned == 1
    assert result.files_skipped >= 2

    defaults = SASTScanner()
    assert defaults.max_file_bytes == 1024 * 1024
    assert defaults.timeout_seconds == 120.0
    for directory in (".git", "node_modules", "vendor", "dist", "build", "__pycache__"):
        assert directory in IGNORED_DIRECTORIES
    assert {".py", ".go", ".java", ".ts", ".tsx"} <= set(EXTENSION_LANGUAGE)

    timed = SASTScanner(timeout_seconds=0.0).scan(tmp_path)
    assert timed.timed_out is True


async def test_ingest_upserts_sast_assets_and_injects_hypotheses(
    tmp_path: Path, client: AsyncClient, db_session: AsyncSession
) -> None:
    _write_repo(tmp_path, SAMPLE_FILES)
    owner_token, _ = await register(client, "sast-owner@example.com")
    workspace_id = uuid.UUID((await create_workspace(client, owner_token, "SAST WS"))["id"])

    scan = await SASTScanner().scan_repository(tmp_path)
    first = await ingest_scan_result(db_session, workspace_id=workspace_id, scan=scan)
    await db_session.commit()
    assert first.assets_upserted == len(scan.routes)
    assert len(first.asset_ids) == len(scan.routes)

    assets = (
        (
            await db_session.execute(
                select(Asset).where(
                    Asset.workspace_id == workspace_id,
                    Asset.source == AssetSource.SAST_EXTRACTED,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(assets) == len(scan.routes)
    assert all(asset.asset_type.value == "API_ENDPOINT" for asset in assets)
    assert all(asset.identifier.startswith("sast://") for asset in assets)
    assert any((asset.custom_attrs or {}).get("requires_auth") is False for asset in assets)
    assert any(asset.risk_score >= 8.0 for asset in assets)

    # Re-ingesting the same scan updates in place (atomic UPSERT, no duplicates).
    second = await ingest_scan_result(db_session, workspace_id=workspace_id, scan=scan)
    await db_session.commit()
    assert second.assets_upserted == len(scan.routes)
    count_after = len(
        (
            await db_session.execute(
                select(Asset.id).where(
                    Asset.workspace_id == workspace_id,
                    Asset.source == AssetSource.SAST_EXTRACTED,
                )
            )
        )
        .scalars()
        .all()
    )
    assert count_after == len(scan.routes)

    engagement = Engagement(
        workspace_id=workspace_id,
        name="SAST engagement",
        status=EngagementStatus.DRAFT,
    )
    db_session.add(engagement)
    await db_session.flush()
    nodes = await inject_sast_hypotheses(
        db_session,
        engagement=engagement,
        hypotheses=scan.hypotheses,
        branch_name="main",
    )
    await db_session.commit()
    assert len(nodes) == len(scan.hypotheses)
    stored = (
        (
            await db_session.execute(
                select(CheckpointNode).where(
                    CheckpointNode.engagement_id == engagement.id,
                    CheckpointNode.node_type == CheckpointNodeType.SAST_HYPOTHESIS,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(stored) == len(scan.hypotheses)
    sample_payload = stored[0].payload or {}
    hypothesis_payload = sample_payload["hypothesis"]
    assert hypothesis_payload["hypothesis_id"]
    assert hypothesis_payload["category"]
    assert hypothesis_payload["verification_hint"]
