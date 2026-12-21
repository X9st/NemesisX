"""Milestone 6 custom sandbox tools: validation, READ_ONLY isolation, execution."""

from __future__ import annotations

import json
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.orchestrator_extensions import load_engagement_extensions
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_user_and_join, create_workspace, register


async def _setup(client: AsyncClient, email: str) -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Custom WS")
    return token, workspace["id"]


async def test_custom_tool_validation_and_read_only_isolation(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, ws_id = await _setup(client, "custom-tool@example.com")

    bad_shell = await client.post(
        f"/api/v1/workspaces/{ws_id}/custom-tools",
        json={
            "name": "shell_tool",
            "description": "bad",
            "parameters_schema": {"type": "object", "properties": {"x": {"type": "string"}}},
            "command_template": "sh -c {{x}}",
            "requires_active_mode": True,
        },
        headers=bearer(token),
    )
    assert bad_shell.status_code == 400, bad_shell.text
    bad_meta = await client.post(
        f"/api/v1/workspaces/{ws_id}/custom-tools",
        json={
            "name": "meta_tool",
            "description": "bad",
            "parameters_schema": {"type": "object", "properties": {"x": {"type": "string"}}},
            "command_template": "echo {{x}}; id",
            "requires_active_mode": True,
        },
        headers=bearer(token),
    )
    assert bad_meta.status_code == 400
    reserved = await client.post(
        f"/api/v1/workspaces/{ws_id}/custom-tools",
        json={"name": "replay_http", "command_template": "echo hi"},
        headers=bearer(token),
    )
    assert reserved.status_code == 400

    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/custom-tools",
        json={
            "name": "echo_probe",
            "description": "Echo a message in sandbox",
            "parameters_schema": {
                "type": "object",
                "properties": {"message": {"type": "string"}},
                "required": ["message"],
            },
            "command_template": "echo {{message}}",
            "requires_active_mode": True,
            "is_enabled": True,
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    tool = created.json()["data"]
    assert tool["requires_active_mode"] is True

    read_only_tool = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/custom-tools",
            json={
                "name": "readonly_echo",
                "description": "Read-only echo",
                "parameters_schema": {"type": "object", "properties": {}},
                "command_template": "echo hello",
                "requires_active_mode": False,
            },
            headers=bearer(token),
        )
    ).json()["data"]

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "tool-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/custom-tools", headers=bearer(auditor_token))
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/custom-tools",
            json={"name": "auditor_tool", "command_template": "echo nope"},
            headers=bearer(auditor_token),
        )
    ).status_code == 403

    # READ_ONLY engagement: active custom tool hidden, read-only custom tool visible.
    read_only_eng = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/engagements",
            json={
                "name": "RO Custom",
                "description": "readonly isolation",
                "operation_mode": "READ_ONLY",
                "skill_ids": [],
                "mcp_server_ids": [],
                "custom_tool_ids": [tool["id"], read_only_tool["id"]],
            },
            headers=bearer(token),
        )
    ).json()["data"]
    ro_id = uuid.UUID(read_only_eng["id"])
    async with get_sessionmaker()() as session:
        eng = await session.get(Engagement, ro_id)
        assert eng is not None
        ext = await load_engagement_extensions(session, eng, build_default_tool_registry())
    ro_names = {spec.name for spec in ext.registry.list_tools("READ_ONLY")}
    active_names = {spec.name for spec in ext.registry.list_tools("ACTIVE_VERIFY")}
    assert "echo_probe" not in ro_names
    assert "readonly_echo" in ro_names
    assert "echo_probe" in active_names
    assert ext.registry.get("echo_probe").permission == "ACTIVE_VERIFY"
    assert ext.registry.get("readonly_echo").permission == "READ_ONLY"

    # READ_ONLY run: Operator asks for the hidden active tool -> blocked observation.
    router = ScriptedRouter()
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Try active tool", "goal": "verify isolation"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {"tool": "echo_probe", "arguments": {"message": "blocked"}},
    )
    gateway = FakeGateway()
    orchestrator = Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        config=OrchestratorConfig(),
    )
    summary = await orchestrator.run_engagement(ro_id)
    assert summary.status == "COMPLETED", summary.final_summary
    assert gateway.tool_calls == []

    # ACTIVE_VERIFY run: custom tool renders argv and executes via runner sandbox.
    active_eng = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/engagements",
            json={
                "name": "Active Custom",
                "description": "run custom tool",
                "operation_mode": "ACTIVE_VERIFY",
                "skill_ids": [],
                "mcp_server_ids": [],
                "custom_tool_ids": [tool["id"]],
            },
            headers=bearer(token),
        )
    ).json()["data"]
    active_id = uuid.UUID(active_eng["id"])
    active_router = ScriptedRouter()
    active_router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Run echo probe", "goal": "probe"},
        {"action": "finalize", "summary": "done"},
    )
    active_router.push(
        "OPERATOR",
        {"tool": "echo_probe", "arguments": {"message": "hello world"}},
    )
    active_gateway = FakeGateway()
    active_orch = Orchestrator(
        session_factory=get_sessionmaker(),
        router=active_router,
        tools=build_default_tool_registry(),
        gateway=active_gateway,
        config=OrchestratorConfig(),
    )
    active_summary = await active_orch.run_engagement(active_id)
    assert active_summary.status == "COMPLETED", active_summary.final_summary
    assert len(active_gateway.tool_calls) == 1
    call = active_gateway.tool_calls[0]
    assert call["tool_name"] == "echo"
    assert json.loads(call["arguments_json"]) == {"args": ["hello world"]}
    assert call["checkpoint_node_id"] is not None

    async with get_sessionmaker()() as session:
        nodes = (
            (
                await session.execute(
                    select(CheckpointNode)
                    .where(CheckpointNode.engagement_id == active_id)
                    .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
                )
            )
            .scalars()
            .all()
        )
    tool_node = next(node for node in nodes if node.node_type.value == "TOOL_CALL")
    assert tool_node.payload["tool"] == "echo_probe"
    assert tool_node.payload["result"]["status_code"] == 200
    assert tool_node.payload["result"]["body_excerpt"] == '{"ok":true}'
    assert tool_node.payload["custom_tools"][0]["name"] == "echo_probe"

    # Update / delete + audit coverage.
    updated = await client.patch(
        f"/api/v1/workspaces/{ws_id}/custom-tools/{tool['id']}",
        json={"is_enabled": False, "description": "disabled"},
        headers=bearer(token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["is_enabled"] is False
    deleted = await client.delete(
        f"/api/v1/workspaces/{ws_id}/custom-tools/{tool['id']}", headers=bearer(token)
    )
    assert deleted.status_code == 200
