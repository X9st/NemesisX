"""Tests for the declarative tool registry and MCP Streamable HTTP client."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.engine.mcp_client import MCPClient, MCPError, register_mcp_tools
from app.engine.tools import (
    PERMISSION_ACTIVE_VERIFY,
    PERMISSION_READ_ONLY,
    ToolRegistry,
    build_default_tool_registry,
)


def test_default_registry_hides_write_tools_in_read_only() -> None:
    registry = build_default_tool_registry()
    read_only_names = {tool.name for tool in registry.list_tools("READ_ONLY")}
    active_names = {tool.name for tool in registry.list_tools("ACTIVE_VERIFY")}

    assert "replay_http" not in read_only_names
    assert "execute_tool" not in read_only_names
    assert "execute_playbook" not in read_only_names
    assert {"search_assets", "memory_search"} <= read_only_names
    assert {"replay_http", "execute_tool", "execute_playbook"} <= active_names
    assert registry.is_visible("replay_http", "ACTIVE_VERIFY") is True
    assert registry.is_visible("replay_http", "READ_ONLY") is False
    spec = registry.get("replay_http")
    assert spec is not None
    assert spec.permission == PERMISSION_ACTIVE_VERIFY
    assert spec.timeout_seconds == 120.0
    assert spec.input_schema["required"] == ["method", "url"]


def test_registry_register_duplicate_and_invalid_permission() -> None:
    registry = ToolRegistry()
    spec = build_default_tool_registry().get("search_assets")
    assert spec is not None
    registry.register(spec)
    try:
        registry.register(spec)
    except ValueError as exc:
        assert "already registered" in str(exc)
    else:
        raise AssertionError("duplicate registration should fail")
    registry.register(spec, replace=True)
    assert registry.get("search_assets") is spec

    from app.engine.tools import ToolSpec

    bad = ToolSpec(name="x", description="x", input_schema={}, permission="ROOT")
    try:
        registry.register(bad)
    except ValueError as exc:
        assert "permission" in str(exc)
    else:
        raise AssertionError("invalid permission should fail")


async def test_mcp_client_json_handshake_and_tool_bridge() -> None:
    calls: list[dict[str, Any]] = []
    headers_seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        headers_seen.append(dict(request.headers))
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "sess-123", "Content-Type": "application/json"},
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "mock-mcp", "version": "1.0"},
                    },
                },
            )
        if method == "notifications/initialized":
            assert "id" not in payload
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
                                "inputSchema": {"type": "object"},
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
                        "content": [{"type": "text", "text": f"called:{payload['params']['name']}"}]
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        client = MCPClient("https://mcp.example.test/mcp", client=http)
        registry = ToolRegistry()
        registered = await register_mcp_tools(registry, client, "asset-server")
        assert {tool.name for tool in registered} == {
            "mcp.asset-server.search_assets",
            "mcp.asset-server.dispatch_scan",
        }
        read_only = registry.get("mcp.asset-server.search_assets")
        active = registry.get("mcp.asset-server.dispatch_scan")
        assert read_only is not None and read_only.permission == PERMISSION_READ_ONLY
        assert active is not None and active.permission == PERMISSION_ACTIVE_VERIFY
        # READ_ONLY mode hides the active MCP tool.
        visible = {tool.name for tool in registry.list_tools("READ_ONLY")}
        assert "mcp.asset-server.search_assets" in visible
        assert "mcp.asset-server.dispatch_scan" not in visible

        assert read_only.handler is not None
        result = await read_only.handler({"query": "type = 'WEB_APP'"})
        assert result["content"][0]["text"] == "called:search_assets"
        assert calls[0]["method"] == "initialize"
        assert calls[1]["method"] == "notifications/initialized"
        assert calls[2]["method"] == "tools/list"
        assert headers_seen[2]["mcp-session-id"] == "sess-123"
        assert client.session_id == "sess-123"


async def test_mcp_client_parses_sse_and_reports_errors() -> None:
    def sse_handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if payload["method"] == "initialize":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": payload["id"], "result": {}},
            )
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        body = (
            "event: message\n"
            + 'data: {"jsonrpc":"2.0","id":'
            + str(payload["id"])
            + ',"result":{"content":[{"type":"text","text":"sse-ok"}]}}\n\n'
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(sse_handler)) as http:
        client = MCPClient("https://mcp.example.test/mcp", client=http)
        result = await client.call_tool("ping_tool", {"x": 1})
    assert result["content"][0]["text"] == "sse-ok"

    def error_handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if payload["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": payload["id"], "result": {}})
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": payload["id"],
                "error": {"code": -32601, "message": "Method not found"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(error_handler)) as http:
        client = MCPClient("https://mcp.example.test/mcp", client=http)
        try:
            await client.list_tools()
        except MCPError as exc:
            assert "Method not found" in str(exc)
        else:
            raise AssertionError("JSON-RPC error should raise MCPError")
