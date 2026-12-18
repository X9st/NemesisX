"""SAST scanner (limits + walk) and ingestion into assets / DAG checkpoints."""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import AssetSource, AssetType, CheckpointNodeType
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.services.finding_service import upsert_asset
from app.sast.extractors import EXTENSION_LANGUAGE, extract_file
from app.sast.models import SASTHypothesis, SASTRoute, SASTScanResult

IGNORED_DIRECTORIES = frozenset(
    {
        ".git",
        ".svn",
        ".hg",
        "node_modules",
        "vendor",
        "dist",
        "build",
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "coverage",
        ".next",
        ".nuxt",
    }
)
MAX_FILE_BYTES = 1 * 1024 * 1024  # 1 MiB per file (docs/03 §7.2)
MAX_REPO_SECONDS = 120.0  # 120 s whole-repository timeout


class SASTScanner:
    """Tree-sitter multi-language repository scanner with OOM guards."""

    def __init__(
        self,
        *,
        max_file_bytes: int = MAX_FILE_BYTES,
        timeout_seconds: float = MAX_REPO_SECONDS,
        ignored_directories: frozenset[str] = IGNORED_DIRECTORIES,
    ) -> None:
        self.max_file_bytes = max_file_bytes
        self.timeout_seconds = timeout_seconds
        self.ignored_directories = ignored_directories

    async def scan_repository(self, root: str | Path) -> SASTScanResult:
        """Run the CPU-bound scan in a worker thread."""
        return await asyncio.to_thread(self.scan, root)

    def scan(self, root: str | Path) -> SASTScanResult:
        root_path = Path(root)
        if not root_path.exists() or not root_path.is_dir():
            raise FileNotFoundError(f"SAST root is not a directory: {root_path}")
        deadline = time.monotonic() + self.timeout_seconds
        result = SASTScanResult(root=str(root_path))
        timed_out = False

        for dirpath, dirnames, filenames in os.walk(root_path):
            dirnames[:] = sorted(name for name in dirnames if name not in self.ignored_directories)
            if time.monotonic() > deadline:
                timed_out = True
                break
            for filename in sorted(filenames):
                extension = os.path.splitext(filename)[1].lower()
                language_key = EXTENSION_LANGUAGE.get(extension)
                if language_key is None:
                    continue
                if time.monotonic() > deadline:
                    timed_out = True
                    break
                file_path = Path(dirpath) / filename
                try:
                    size = file_path.stat().st_size
                except OSError:
                    result.files_skipped += 1
                    continue
                if size > self.max_file_bytes:
                    result.files_skipped += 1
                    continue
                try:
                    code = file_path.read_bytes()
                except OSError:
                    result.files_skipped += 1
                    continue
                if b"\x00" in code[:1024]:
                    result.files_skipped += 1
                    continue
                relative = file_path.relative_to(root_path).as_posix()
                try:
                    extraction = extract_file(code, language_key, relative)
                except Exception:  # pragma: no cover - defensive against parser crashes
                    result.files_skipped += 1
                    continue
                result.files_scanned += 1
                result.routes.extend(extraction.routes)
                result.hypotheses.extend(extraction.hypotheses)
            if timed_out:
                break

        result.timed_out = timed_out
        _attach_route_context(result)
        return result


def _attach_route_context(result: SASTScanResult) -> None:
    """Attach enclosing route context to sink hypotheses in the same file."""
    routes_by_file: dict[str, list[SASTRoute]] = {}
    for route in result.routes:
        routes_by_file.setdefault(route.file_path, []).append(route)
    for hypothesis in result.hypotheses:
        if hypothesis.route_path is not None:
            continue
        for route in routes_by_file.get(hypothesis.file_path, []):
            if route.start_line <= hypothesis.start_line <= route.end_line:
                hypothesis.route_path = route.route_path
                hypothesis.http_method = route.http_method
                break


@dataclass(slots=True)
class SASTIngestResult:
    assets_upserted: int = 0
    routes: list[SASTRoute] = field(default_factory=list)
    hypotheses: list[SASTHypothesis] = field(default_factory=list)
    asset_ids: dict[str, str] = field(default_factory=dict)


async def ingest_scan_result(
    session: AsyncSession,
    *,
    workspace_id: Any,
    scan: SASTScanResult,
) -> SASTIngestResult:
    """Atomically upsert extracted routes as SAST_EXTRACTED API_ENDPOINT assets."""
    outcome = SASTIngestResult(routes=list(scan.routes), hypotheses=list(scan.hypotheses))
    risk_by_file: dict[str, float] = {}
    for hypothesis in scan.hypotheses:
        if hypothesis.category in {"MISSING_AUTH", "SQLI_SINK", "CMD_EXEC"}:
            risk_by_file[hypothesis.file_path] = max(
                risk_by_file.get(hypothesis.file_path, 0.0), 8.0
            )
        elif hypothesis.category in {"SSRF_SINK", "DESERIALIZATION", "HIDDEN_ROUTE"}:
            risk_by_file[hypothesis.file_path] = max(
                risk_by_file.get(hypothesis.file_path, 0.0), 6.0
            )

    for route in scan.routes:
        identifier = f"sast://{route.framework}{route.route_path}#{route.http_method.lower()}"
        asset_id = await upsert_asset(
            session,
            workspace_id=workspace_id,
            asset_type=AssetType.API_ENDPOINT,
            identifier=identifier,
            normalized_host=f"sast.{route.framework}",
            source=AssetSource.SAST_EXTRACTED,
            tech_stack=[route.framework],
            tags=["sast", route.framework, route.http_method.lower()],
            custom_attrs={
                "http_method": route.http_method,
                "route_path": route.route_path,
                "handler": route.handler,
                "file_path": route.file_path,
                "start_line": route.start_line,
                "end_line": route.end_line,
                "requires_auth": route.requires_auth,
            },
            risk_score=risk_by_file.get(route.file_path, 0.0),
        )
        outcome.assets_upserted += 1
        outcome.asset_ids[identifier] = str(asset_id)
    await session.flush()
    return outcome


async def inject_sast_hypotheses(
    session: AsyncSession,
    *,
    engagement: Engagement,
    hypotheses: list[SASTHypothesis],
    parent_id: Any = None,
    branch_name: str = "main",
) -> list[CheckpointNode]:
    """Persist SAST hypotheses as SAST_HYPOTHESIS checkpoint nodes in the DAG."""
    nodes: list[CheckpointNode] = []
    for hypothesis in hypotheses:
        node = CheckpointNode(
            engagement_id=engagement.id,
            parent_id=parent_id,
            branch_name=branch_name,
            node_type=CheckpointNodeType.SAST_HYPOTHESIS,
            state_snapshot={},
            payload={"hypothesis": hypothesis.model_dump(mode="json")},
        )
        session.add(node)
        nodes.append(node)
    await session.flush()
    return nodes
