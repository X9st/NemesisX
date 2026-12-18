"""Minimal MCP (Streamable HTTP) JSON-RPC 2.0 client and tool bridge.

Only the public JSON-RPC handshake is implemented: ``initialize``,
``notifications/initialized``, ``tools/list`` and ``tools/call``. Responses may
be plain ``application/json`` or a single SSE stream carrying a ``data:`` JSON
message.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.engine.tools import (
    PERMISSION_ACTIVE_VERIFY,
    PERMISSION_READ_ONLY,
    ToolRegistry,
    ToolSpec,
)

PROTOCOL_VERSION = "2025-03-26"


class MCPError(RuntimeError):
    """Raised on JSON-RPC errors or malformed MCP responses."""


@dataclass(slots=True)
class MCPClient:
    """Streamable HTTP MCP client bound to one server endpoint."""

    endpoint: str
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = 10.0
    client: httpx.AsyncClient | None = None
    session_id: str | None = None
    _next_id: int = 0
    _initialized: bool = False

    def _request_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        headers.update(self.headers)
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _next_request_id(self) -> int:
        self._next_id += 1
        return self._next_id

    async def _post(self, payload: dict[str, Any]) -> httpx.Response:
        if self.client is not None:
            return await self.client.post(
                self.endpoint,
                headers=self._request_headers(),
                json=payload,
                timeout=self.timeout,
            )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            return await client.post(
                self.endpoint,
                headers=self._request_headers(),
                json=payload,
            )

    @staticmethod
    def _parse_body(response: httpx.Response) -> dict[str, Any]:
        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            data_lines: list[str] = []
            for raw_line in response.text.splitlines():
                line = raw_line.strip()
                if line.startswith("data:"):
                    data_lines.append(line[len("data:") :].strip())
                elif line.startswith("event:") or not line:
                    if data_lines:
                        break
            if not data_lines:
                raise MCPError("SSE response contained no data event")
            try:
                parsed = json.loads("\n".join(data_lines))
            except json.JSONDecodeError as exc:
                raise MCPError(f"invalid JSON in SSE data event: {exc}") from exc
            if not isinstance(parsed, dict):
                raise MCPError("MCP response must be a JSON object")
            return parsed
        try:
            parsed = response.json()
        except ValueError as exc:
            raise MCPError(
                f"MCP endpoint returned non-JSON response ({response.status_code})"
            ) from exc
        if not isinstance(parsed, dict):
            raise MCPError("MCP response must be a JSON object")
        return parsed

    async def _rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._next_request_id(),
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        response = await self._post(payload)
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self.session_id = session_id
        if response.status_code >= 400:
            raise MCPError(f"MCP HTTP error {response.status_code} for {method}")
        body = self._parse_body(response)
        if "error" in body and body["error"] is not None:
            error = body["error"]
            if isinstance(error, dict):
                raise MCPError(f"MCP error {error.get('code')}: {error.get('message')}")
            raise MCPError(f"MCP error: {error}")
        return body.get("result")

    async def initialize(self) -> dict[str, Any]:
        result = await self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "nemesisx-control-plane", "version": "0.1.0"},
            },
        )
        await self._notify("notifications/initialized")
        self._initialized = True
        return result if isinstance(result, dict) else {}

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        response = await self._post(payload)
        if response.status_code >= 400 and response.status_code != 202:
            raise MCPError(f"MCP notification {method} failed with HTTP {response.status_code}")

    async def list_tools(self) -> list[dict[str, Any]]:
        if not self._initialized:
            await self.initialize()
        result = await self._rpc("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            return []
        return [tool for tool in tools if isinstance(tool, dict) and tool.get("name")]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        if not self._initialized:
            await self.initialize()
        return await self._rpc("tools/call", {"name": name, "arguments": arguments or {}})


async def register_mcp_tools(
    registry: ToolRegistry,
    client: MCPClient,
    server_name: str,
) -> list[ToolSpec]:
    """Discover an MCP server's tools and register them in the ToolRegistry.

    Tools annotated with ``readOnlyHint: true`` become READ_ONLY; everything
    else defaults to ACTIVE_VERIFY so READ_ONLY engagements cannot see it.
    """
    registered: list[ToolSpec] = []
    for tool in await client.list_tools():
        tool_name = str(tool["name"])
        annotations = tool.get("annotations")
        read_only = isinstance(annotations, dict) and bool(annotations.get("readOnlyHint"))
        schema = tool.get("inputSchema")
        input_schema = schema if isinstance(schema, dict) else {"type": "object"}
        description = str(tool.get("description") or f"MCP tool {tool_name} from {server_name}")

        async def _call(
            arguments: dict[str, Any],
            *,
            _client: MCPClient = client,
            _tool_name: str = tool_name,
        ) -> Any:
            return await _client.call_tool(_tool_name, arguments)

        spec = ToolSpec(
            name=f"mcp.{server_name}.{tool_name}",
            description=description,
            input_schema=input_schema,
            permission=PERMISSION_READ_ONLY if read_only else PERMISSION_ACTIVE_VERIFY,
            executor="mcp",
            handler=_call,
            metadata={"mcp_server": server_name, "mcp_tool": tool_name},
        )
        registry.register(spec, replace=True)
        registered.append(spec)
    return registered
