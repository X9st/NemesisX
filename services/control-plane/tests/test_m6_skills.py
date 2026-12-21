"""Milestone 6 skills: import parsing, CRUD/RBAC/audit and orchestrator injection."""

from __future__ import annotations

import io
import uuid
import zipfile
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.domain.models.audit import AuditLog
from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_user_and_join, create_workspace, register

SKILL_MD = """---
name: "IDOR 检查方法论"
description: "针对订单类接口的越权检查步骤"
tags:
  - idor
  - authorization
---

# IDOR 检查方法论

UNIQUE_SKILL_MARKER 先枚举对象 ID，再对比不同账号响应。
"""


def _zip_bytes(files: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            archive.writestr(name, data)
    return buffer.getvalue()


async def _setup(client: AsyncClient, email: str = "skill-owner@example.com") -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Skills WS")
    return token, workspace["id"]


async def test_skill_markdown_import_parses_frontmatter_and_audits(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id = await _setup(client)
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("idor-playbook.md", SKILL_MD.encode("utf-8"), "text/markdown")},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["name"] == "IDOR 检查方法论"
    assert data["description"] == "针对订单类接口的越权检查步骤"
    assert data["tags"] == ["idor", "authorization"]
    assert data["source_type"] == "import_md"
    assert data["is_enabled"] is True
    assert "UNIQUE_SKILL_MARKER" in data["content"]
    assert "---" not in data["content"][:3]

    logs = (
        (
            await db_session.execute(
                select(AuditLog).where(
                    AuditLog.workspace_id == uuid.UUID(ws_id),
                    AuditLog.action == "skill.imported",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(logs) == 1
    assert logs[0].resource_id == data["id"]


async def test_skill_zip_import_extracts_root_or_nested_skill_and_references(
    client: AsyncClient,
) -> None:
    token, ws_id = await _setup(client, "skill-zip@example.com")
    nested = _zip_bytes(
        {
            "idor-skill/SKILL.md": SKILL_MD,
            "idor-skill/references/checklist.md": "# Checklist\nConfirm object ownership checks.",
            "idor-skill/scripts/probe.py": "print('probe')\n",
        }
    )
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("idor-pack.zip", nested, "application/zip")},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["name"] == "IDOR 检查方法论"
    assert data["source_type"] == "import_zip"
    content = data["content"]
    assert "UNIQUE_SKILL_MARKER" in content
    assert "参考文件摘要" in content
    assert "references/checklist.md" in content
    assert "scripts/probe.py" in content
    assert "Confirm object ownership checks" in content

    root = _zip_bytes({"SKILL.md": "---\nname: Root Skill\ntags: a, b\n---\n\nRoot body\n"})
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("root.zip", root, "application/zip")},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    root_data = response.json()["data"]
    assert root_data["name"] == "Root Skill"
    assert root_data["tags"] == ["a", "b"]
    assert root_data["content"].strip() == "Root body"


async def test_skill_import_rejects_zip_traversal_and_oversize(client: AsyncClient) -> None:
    token, ws_id = await _setup(client, "skill-evil@example.com")

    traversal = _zip_bytes({"../evil.md": "pwned", "SKILL.md": "ok"})
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("evil.zip", traversal, "application/zip")},
        headers=bearer(token),
    )
    assert response.status_code == 400, response.text
    assert "路径穿越" in response.json()["detail"]

    absolute = _zip_bytes({"/etc/passwd": "x", "SKILL.md": "ok"})
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("abs.zip", absolute, "application/zip")},
        headers=bearer(token),
    )
    assert response.status_code == 400, response.text

    no_skill = _zip_bytes({"deep/nested/SKILL.md": "too deep"})
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("nested.zip", no_skill, "application/zip")},
        headers=bearer(token),
    )
    assert response.status_code == 400, response.text
    assert "SKILL.md" in response.json()["detail"]

    unsupported = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("tool.exe", b"MZ", "application/octet-stream")},
        headers=bearer(token),
    )
    assert unsupported.status_code == 400, unsupported.text

    listing = await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    assert listing.status_code == 200
    items = listing.json()["data"]
    assert len(items) == 4
    assert all(item["source_type"] == "builtin" for item in items)


async def test_skill_crud_rbac_and_audit(client: AsyncClient, db_session: Any) -> None:
    token, ws_id = await _setup(client, "skill-crud@example.com")
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills",
        json={
            "name": "SSRF 方法论",
            "description": "内网探测边界",
            "content": "# SSRF\n检查 URL 参数",
            "tags": ["ssrf", "ssrf", " #network "],
            "is_enabled": False,
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    skill = created.json()["data"]
    assert skill["source_type"] == "manual"
    assert skill["tags"] == ["ssrf", "network"]
    skill_id = skill["id"]

    fetched = await client.get(
        f"/api/v1/workspaces/{ws_id}/skills/{skill_id}", headers=bearer(token)
    )
    assert fetched.status_code == 200
    patched = await client.patch(
        f"/api/v1/workspaces/{ws_id}/skills/{skill_id}",
        json={"is_enabled": True, "name": "SSRF 验证方法论"},
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["is_enabled"] is True
    assert patched.json()["data"]["name"] == "SSRF 验证方法论"

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "skill-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(auditor_token))
    ).status_code == 200
    denied = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills",
        json={"name": "x", "content": "y"},
        headers=bearer(auditor_token),
    )
    assert denied.status_code == 403, denied.text
    denied_import = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills/import",
        files={"file": ("a.md", b"# hi", "text/markdown")},
        headers=bearer(auditor_token),
    )
    assert denied_import.status_code == 403
    denied_patch = await client.patch(
        f"/api/v1/workspaces/{ws_id}/skills/{skill_id}",
        json={"is_enabled": False},
        headers=bearer(auditor_token),
    )
    assert denied_patch.status_code == 403
    denied_delete = await client.delete(
        f"/api/v1/workspaces/{ws_id}/skills/{skill_id}", headers=bearer(auditor_token)
    )
    assert denied_delete.status_code == 403

    deleted = await client.delete(
        f"/api/v1/workspaces/{ws_id}/skills/{skill_id}", headers=bearer(token)
    )
    assert deleted.status_code == 200
    assert (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/skills/{skill_id}", headers=bearer(token)
        )
    ).status_code == 404
    actions = {
        row.action
        for row in (
            (
                await db_session.execute(
                    select(AuditLog).where(AuditLog.workspace_id == uuid.UUID(ws_id))
                )
            )
            .scalars()
            .all()
        )
    }
    assert {"skill.created", "skill.updated", "skill.deleted"} <= actions


async def test_engagement_binding_defaults_and_skill_injection(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id = await _setup(client, "skill-orch@example.com")
    enabled = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/skills",
            json={
                "name": "Bound Skill",
                "description": "methodology",
                "content": "UNIQUE_SKILL_MARKER follow these steps",
                "tags": ["web"],
                "is_enabled": True,
            },
            headers=bearer(token),
        )
    ).json()["data"]
    disabled = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/skills",
            json={
                "name": "Disabled Skill",
                "content": "DISABLED_MARKER",
                "is_enabled": False,
            },
            headers=bearer(token),
        )
    ).json()["data"]

    inherited = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={
            "name": "Inherit Skills",
            "description": "Assess example.com",
            "operation_mode": "READ_ONLY",
        },
        headers=bearer(token),
    )
    assert inherited.status_code == 201, inherited.text
    inherited_data = inherited.json()["data"]
    listed_skills = (
        await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    ).json()["data"]
    builtin_ids = {
        item["id"] for item in listed_skills if item["source_type"] == "builtin"
    }
    assert len(builtin_ids) == 4
    assert set(inherited_data["skill_ids"]) == builtin_ids | {enabled["id"]}
    assert disabled["id"] not in inherited_data["skill_ids"]

    explicit = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={
            "name": "Explicit Empty",
            "description": "Assess example.com",
            "operation_mode": "READ_ONLY",
            "skill_ids": [],
        },
        headers=bearer(token),
    )
    assert explicit.status_code == 201
    assert explicit.json()["data"]["skill_ids"] == []

    bad_binding = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={
            "name": "Bad Binding",
            "operation_mode": "READ_ONLY",
            "skill_ids": [str(uuid.uuid4())],
        },
        headers=bearer(token),
    )
    assert bad_binding.status_code == 400, bad_binding.text

    engagement_id = uuid.UUID(inherited_data["id"])
    router = ScriptedRouter()
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Search known assets", "goal": "map surface"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {"tool": "search_assets", "arguments": {"query": "type = 'WEB_APP'"}},
    )
    orchestrator = Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=FakeGateway(),
        embedder=HashEmbedder(),
        config=OrchestratorConfig(),
    )
    summary = await orchestrator.run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary

    strategist_prompt = router.requests_for("STRATEGIST")[0].messages[0].content
    operator_prompt = router.requests_for("OPERATOR")[0].messages[0].content
    assert "UNIQUE_SKILL_MARKER follow these steps" in strategist_prompt
    assert "Bound Skill" in strategist_prompt
    assert "UNIQUE_SKILL_MARKER follow these steps" in operator_prompt
    assert "DISABLED_MARKER" not in strategist_prompt

    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        await session.refresh(engagement)
        assert set(engagement.skill_ids) == builtin_ids | {enabled["id"]}
        nodes = (
            (
                await session.execute(
                    select(CheckpointNode)
                    .where(CheckpointNode.engagement_id == engagement_id)
                    .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
                )
            )
            .scalars()
            .all()
        )
    root_skills = nodes[0].payload["skills"]
    assert {item["id"] for item in root_skills} == builtin_ids | {enabled["id"]}
    bound_skill = next(item for item in root_skills if item["id"] == enabled["id"])
    assert bound_skill["name"] == "Bound Skill"
    tool_nodes = [node for node in nodes if node.node_type.value == "TOOL_CALL"]
    assert tool_nodes
    assert any(item["id"] == enabled["id"] for item in tool_nodes[0].payload["skills"])
