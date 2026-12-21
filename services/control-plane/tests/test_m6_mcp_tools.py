"""Milestone 6 MCP servers & custom sandbox tools: sync, bridge, mode isolation."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api import mcp_servers as mcp_api
from app.core.errors import BadRequestError
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.identity import SecretVault
from app.engine import mcp_service
from app.engine.mcp_client import MCPClient, MCPError
from app.engine.mcp_service import validate_mcp_endpoint
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.orchestrator_extensions import load_engagement_extensions
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_user_and_join, create_workspace, register


def _mock_mcp_handler(
    seen_auth: list[str] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen_auth is not None:
            seen_auth.append(request.headers.get("authorization", ""))
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "mcp-sess-1", "Content-Type": "application/json"},
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"protocolVersion": "2025-03-26"},
                },
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "search_assets",
                                "description": "Read-only asset lookup",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {"query": {"type": "string"}},
                                },
                                "annotations": {"readOnlyHint": True},
                            },
                            {
                                "name": "dispatch_scan",
                                "description": "Launch an active scan",
                                "inputSchema": {"type": "object"},
                            },
                        ]
                    },
                },
            )
        if method == "tools/call":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "content": [
                            {"type": "text", "text": f"mcp-result-ok:{payload['params']['name']}"}
                        ]
                    },
                },
            )
        return httpx.Response(404)

    return handler


async def _setup(client: AsyncClient, email: str) -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "MCP WS")
    return token, workspace["id"]


async def test_mcp_server_crud_secret_encryption_sync_and_ssrf(
    client: AsyncClient, db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, ws_id = await _setup(client, "mcp-sync@example.com")
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/mcp-servers",
        json={
            "name": "asset-server",
            "description": "internal asset lookup",
            "transport": "streamable_http",
            "endpoint_url": "https://mcp.example.test/mcp",
            "api_key": "sk-mcp-secret",
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    server = created.json()["data"]
    assert server["status"] == "UNKNOWN"
    assert server["cached_tools"] == []
    assert server["secret_id"] is not None
    assert "sk-mcp-secret" not in json.dumps(server)

    secret_row = await db_session.get(SecretVault, uuid.UUID(server["secret_id"]))
    assert secret_row is not None
    await db_session.refresh(secret_row)
    assert secret_row.secret_type.value == "MCP_TOKEN"
    assert secret_row.encrypted_payload.startswith("enc:v1:")
    assert "sk-mcp-secret" not in secret_row.encrypted_payload

    # URL validation rejects bad schemes and inline credentials.
    bad_url = await client.post(
        f"/api/v1/workspaces/{ws_id}/mcp-servers",
        json={"name": "bad", "transport": "sse", "endpoint_url": "ftp://mcp.example.test/sse"},
        headers=bearer(token),
    )
    assert bad_url.status_code == 400
    creds_url = await client.post(
        f"/api/v1/workspaces/{ws_id}/mcp-servers",
        json={
            "name": "bad2",
            "transport": "sse",
            "endpoint_url": "https://user:pass@mcp.example.test/sse",
        },
        headers=bearer(token),
    )
    assert creds_url.status_code == 400

    # SSRF policy: loopback blocked by default, whitelist allows it.
    with pytest.raises(BadRequestError):
        await validate_mcp_endpoint("http://127.0.0.1:9000/mcp", allowed_hosts=[])
    assert (
        await validate_mcp_endpoint("http://127.0.0.1:9000/mcp", allowed_hosts=["127.0.0.1"])
        == "http://127.0.0.1:9000/mcp"
    )

    seen_auth: list[str] = []
    monkeypatch.setattr(
        mcp_service,
        "create_mcp_client",
        lambda **kwargs: MCPClient(
            kwargs["endpoint_url"],
            headers=kwargs["headers"],
            timeout=5.0,
            transport=kwargs["transport"],
            client=httpx.AsyncClient(transport=httpx.MockTransport(_mock_mcp_handler(seen_auth))),
        ),
    )

    async def _allow(url: str, **_: Any) -> str:
        return url

    monkeypatch.setattr(mcp_api, "validate_mcp_endpoint", _allow)
    synced = await client.post(
        f"/api/v1/workspaces/{ws_id}/mcp-servers/{server['id']}/sync",
        headers=bearer(token),
    )
    assert synced.status_code == 200, synced.text
    synced_data = synced.json()["data"]
    assert synced_data["status"] == "CONNECTED"
    assert synced_data["last_synced_at"] is not None
    assert [tool["name"] for tool in synced_data["cached_tools"]] == [
        "search_assets",
        "dispatch_scan",
    ]
    assert synced_data["cached_tools"][0]["annotations"]["readOnlyHint"] is True
    assert any(auth == "Bearer sk-mcp-secret" for auth in seen_auth)

    # Updating endpoint clears cached tools and status.
    updated = await client.patch(
        f"/api/v1/workspaces/{ws_id}/mcp-servers/{server['id']}",
        json={"description": "updated", "is_enabled": False},
        headers=bearer(token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["description"] == "updated"
    assert updated.json()["data"]["is_enabled"] is False
    # Keep cached tools when only metadata changed.
    assert len(updated.json()["data"]["cached_tools"]) == 2

    # Sync failure persists ERROR status and returns 502.
    async def _boom(**_: Any) -> tuple[list[dict[str, Any]], int]:
        raise MCPError("upstream down")

    monkeypatch.setattr(mcp_api, "fetch_server_tools", _boom)
    failed = await client.post(
        f"/api/v1/workspaces/{ws_id}/mcp-servers/{server['id']}/sync",
        headers=bearer(token),
    )
    assert failed.status_code == 502, failed.text
    fetched = await client.get(
        f"/api/v1/workspaces/{ws_id}/mcp-servers/{server['id']}", headers=bearer(token)
    )
    assert fetched.json()["data"]["status"] == "ERROR"

    # Auditor is read-only.
    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "mcp-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/mcp-servers", headers=bearer(auditor_token))
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/mcp-servers",
            json={"name": "x", "transport": "sse", "endpoint_url": "https://x.example.test/sse"},
            headers=bearer(auditor_token),
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/mcp-servers/{server['id']}/sync",
            headers=bearer(auditor_token),
        )
    ).status_code == 403

    deleted = await client.delete(
        f"/api/v1/workspaces/{ws_id}/mcp-servers/{server['id']}", headers=bearer(token)
    )
    assert deleted.status_code == 200


async def test_orchestrator_mcp_tool_bridge_records_checkpoint(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, ws_id = await _setup(client, "mcp-orch@example.com")
    server = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/mcp-servers",
            json={
                "name": "asset-server",
                "transport": "streamable_http",
                "endpoint_url": "https://mcp.example.test/mcp",
                "api_key": "sk-mcp-secret",
            },
            headers=bearer(token),
        )
    ).json()["data"]
    monkeypatch.setattr(
        mcp_service,
        "create_mcp_client",
        lambda **kwargs: MCPClient(
            kwargs["endpoint_url"],
            headers=kwargs["headers"],
            timeout=5.0,
            transport=kwargs["transport"],
            client=httpx.AsyncClient(transport=httpx.MockTransport(_mock_mcp_handler())),
        ),
    )
    monkeypatch.setattr(mcp_api, "validate_mcp_endpoint", lambda url, **_: _async(url))
    monkeypatch.setattr(mcp_service, "validate_mcp_endpoint", lambda url, **_: _async(url))
    synced = await client.post(
        f"/api/v1/workspaces/{ws_id}/mcp-servers/{server['id']}/sync",
        headers=bearer(token),
    )
    assert synced.status_code == 200, synced.text

    engagement = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/engagements",
            json={
                "name": "MCP Bridge",
                "description": "Use MCP asset lookup",
                "operation_mode": "READ_ONLY",
                "mcp_server_ids": [server["id"]],
                "skill_ids": [],
                "custom_tool_ids": [],
            },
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
    assert extensions.registry.get("mcp.asset-server.search_assets") is not None
    read_only_names = {
        tool.name for tool in extensions.registry.list_tools("READ_ONLY")
    }
    active_names = {
        tool.name for tool in extensions.registry.list_tools("ACTIVE_VERIFY")
    }
    assert "mcp.asset-server.search_assets" in read_only_names
    assert "mcp.asset-server.dispatch_scan" not in read_only_names
    assert "mcp.asset-server.dispatch_scan" in active_names

    router = ScriptedRouter()
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Lookup assets via MCP", "goal": "map surface"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "mcp.asset-server.search_assets",
            "arguments": {"query": "orders"},
            "rationale": "query asset index",
        },
    )
    gateway = FakeGateway()
    orchestrator = Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        config=OrchestratorConfig(),
    )
    summary = await orchestrator.run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    assert gateway.tool_calls == []

    async with get_sessionmaker()() as session:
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
    tool_nodes = [node for node in nodes if node.node_type.value == "TOOL_CALL"]
    assert len(tool_nodes) == 1
    payload = tool_nodes[0].payload
    assert payload["tool"] == "mcp.asset-server.search_assets"
    assert payload["result"]["status_code"] == 200
    assert "mcp-result-ok:search_assets" in payload["result"]["body_excerpt"]
    assert isinstance(payload["duration_ms"], int) and payload["duration_ms"] >= 0
    assert payload["mcp_servers"][0]["name"] == "asset-server"
    assert payload["mcp_servers"][0]["tool_count"] == 2


async def _async(value: Any) -> Any:
    return value


async def test_mcp_client_sse_transport_handshake() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=b"event: endpoint\ndata: /messages?sessionId=sse-1\n\n",
            )
        payload = json.loads(request.content)
        if payload.get("method") == "initialize":
            body = {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {"protocolVersion": "2024-11-05"},
            }
            return httpx.Response(200, json=body)
        if payload.get("method") == "notifications/initialized":
            return httpx.Response(202)
        if payload.get("method") == "tools/call":
            body = {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {"content": [{"type": "text", "text": "sse-transport-ok"}]},
            }
            return httpx.Response(200, json=body)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = MCPClient(
            "https://mcp.example.test/sse",
            transport="sse",
            timeout=3.0,
            client=http,
        )
        try:
            result = await client.call_tool("ping", {"x": 1})
        finally:
            await client.aclose()
    assert result["content"][0]["text"] == "sse-transport-ok"
