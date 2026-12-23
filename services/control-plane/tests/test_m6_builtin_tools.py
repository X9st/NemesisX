"""Built-in tool catalog, call-count aggregation, overrides and RBAC tests."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.domain.enums import CheckpointNodeType
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.orchestrator_extensions import load_engagement_extensions
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.helpers import bearer, create_user_and_join, create_workspace, register


async def _setup(client: AsyncClient, email: str) -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Builtin WS")
    return token, workspace["id"]


async def test_list_builtin_tools_catalog_and_call_count_aggregation(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id = await _setup(client, "builtin-list@example.com")
    engagement = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/engagements",
            json={"name": "Count WS", "operation_mode": "READ_ONLY"},
            headers=bearer(token),
        )
    ).json()["data"]
    engagement_id = uuid.UUID(engagement["id"])
    db_session.add_all(
        [
            CheckpointNode(
                engagement_id=engagement_id,
                branch_name="main",
                node_type=CheckpointNodeType.TOOL_CALL,
                state_snapshot={},
                payload={"tool": "replay_http"},
            ),
            CheckpointNode(
                engagement_id=engagement_id,
                branch_name="main",
                node_type=CheckpointNodeType.TOOL_CALL,
                state_snapshot={},
                payload={"tool": "replay_http"},
            ),
            CheckpointNode(
                engagement_id=engagement_id,
                branch_name="main",
                node_type=CheckpointNodeType.TOOL_CALL,
                state_snapshot={},
                payload={"tool": "memory_search"},
            ),
            CheckpointNode(
                engagement_id=engagement_id,
                branch_name="main",
                node_type=CheckpointNodeType.TOOL_CALL,
                state_snapshot={},
                payload={"tool": "mcp.asset-server.search_assets"},
            ),
            CheckpointNode(
                engagement_id=engagement_id,
                branch_name="main",
                node_type=CheckpointNodeType.PLAN,
                state_snapshot={},
                payload={"tool": "replay_http"},
            ),
        ]
    )
    await db_session.commit()

    response = await client.get(
        f"/api/v1/workspaces/{ws_id}/builtin-tools", headers=bearer(token)
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]
    names = [item["name"] for item in items]
    assert names == [
        "replay_http",
        "execute_playbook",
        "execute_tool",
        "search_assets",
        "memory_search",
    ]
    by_name = {item["name"]: item for item in items}

    replay = by_name["replay_http"]
    assert replay["display_name"] == "HTTP 流量重放"
    assert replay["category"] == "漏洞验证"
    assert replay["bound_roles"] == ["执行引擎"]
    assert replay["requires_active_mode"] is False
    assert replay["parameters_schema"]["required"] == ["method", "url"]
    assert replay["call_count"] == 2
    assert replay["is_enabled"] is True
    assert replay["custom_prompt"] is None
    assert replay["is_core"] is True

    memory = by_name["memory_search"]
    assert memory["display_name"] == "经验记忆检索"
    assert memory["category"] == "编排协作"
    assert memory["requires_active_mode"] is False
    assert memory["call_count"] == 1
    assert memory["is_core"] is False

    assert by_name["execute_playbook"]["bound_roles"] == ["复测引擎"]
    assert by_name["search_assets"]["call_count"] == 0
    assert by_name["execute_tool"]["display_name"] == "沙箱安全工具执行"


async def test_builtin_tool_patch_reset_rbac_and_audit(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id = await _setup(client, "builtin-owner@example.com")
    base = f"/api/v1/workspaces/{ws_id}/builtin-tools"

    patched = await client.patch(
        f"{base}/memory_search",
        json={"is_enabled": False, "custom_prompt": "只在复盘历史漏洞时调用"},
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["is_enabled"] is False
    assert data["custom_prompt"] == "只在复盘历史漏洞时调用"
    assert data["is_core"] is False

    listed = await client.get(base, headers=bearer(token))
    listed_memory = next(
        item for item in listed.json()["data"] if item["name"] == "memory_search"
    )
    assert listed_memory["is_enabled"] is False
    assert listed_memory["custom_prompt"] == "只在复盘历史漏洞时调用"

    denied_core = await client.patch(
        f"{base}/replay_http",
        json={"is_enabled": False},
        headers=bearer(token),
    )
    assert denied_core.status_code == 400, denied_core.text
    core_prompt = await client.patch(
        f"{base}/replay_http",
        json={"custom_prompt": "必须校验授权范围与目标作用域"},
        headers=bearer(token),
    )
    assert core_prompt.status_code == 200, core_prompt.text
    assert core_prompt.json()["data"]["custom_prompt"] == "必须校验授权范围与目标作用域"
    assert core_prompt.json()["data"]["is_enabled"] is True

    missing = await client.patch(
        f"{base}/not_a_tool", json={"is_enabled": False}, headers=bearer(token)
    )
    assert missing.status_code == 404
    empty = await client.patch(f"{base}/memory_search", json={}, headers=bearer(token))
    assert empty.status_code == 422

    reset_core = await client.patch(
        f"{base}/replay_http", json={"reset_to_default": True}, headers=bearer(token)
    )
    assert reset_core.status_code == 200
    assert reset_core.json()["data"]["custom_prompt"] is None

    reset_memory = await client.delete(f"{base}/memory_search", headers=bearer(token))
    assert reset_memory.status_code == 200, reset_memory.text
    assert reset_memory.json()["data"]["is_enabled"] is True
    assert reset_memory.json()["data"]["custom_prompt"] is None

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "builtin-auditor@example.com", "SECURITY_AUDITOR"
    )
    operator_token, _ = await create_user_and_join(
        client, token, ws_id, "builtin-operator@example.com", "REDTEAM_OPERATOR"
    )
    assert (
        await client.get(base, headers=bearer(auditor_token))
    ).status_code == 200
    assert (
        await client.patch(
            f"{base}/memory_search",
            json={"is_enabled": False},
            headers=bearer(auditor_token),
        )
    ).status_code == 403
    assert (
        await client.delete(f"{base}/memory_search", headers=bearer(auditor_token))
    ).status_code == 403
    assert (
        await client.patch(
            f"{base}/memory_search",
            json={"is_enabled": False},
            headers=bearer(operator_token),
        )
    ).status_code == 403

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
    assert {"builtin_tool.updated", "builtin_tool.reset"} <= actions


async def test_builtin_overrides_applied_to_orchestrator_registry(
    client: AsyncClient,
) -> None:
    token, ws_id = await _setup(client, "builtin-orch@example.com")
    base = f"/api/v1/workspaces/{ws_id}/builtin-tools"
    assert (
        await client.patch(
            f"{base}/memory_search", json={"is_enabled": False}, headers=bearer(token)
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"{base}/search_assets",
            json={"custom_prompt": "优先按 host 标签过滤资产"},
            headers=bearer(token),
        )
    ).status_code == 200

    engagement = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/engagements",
            json={"name": "Override WS", "operation_mode": "READ_ONLY"},
            headers=bearer(token),
        )
    ).json()["data"]
    engagement_id = uuid.UUID(engagement["id"])
    async with get_sessionmaker()() as session:
        eng = await session.get(Engagement, engagement_id)
        assert eng is not None
        extensions = await load_engagement_extensions(
            session, eng, build_default_tool_registry()
        )
    assert extensions.registry.get("memory_search") is None
    assert "memory_search" not in {
        spec.name for spec in extensions.registry.list_tools("ACTIVE_VERIFY")
    }
    search_spec = extensions.registry.get("search_assets")
    assert search_spec is not None
    assert "调用提示：优先按 host 标签过滤资产" in search_spec.description
    assert "replay_http" in {
        spec.name for spec in extensions.registry.list_tools("ACTIVE_VERIFY")
    }
