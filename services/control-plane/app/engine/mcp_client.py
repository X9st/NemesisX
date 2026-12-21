"""MCP JSON-RPC 2.0 client (Streamable HTTP + legacy SSE) and tool bridge.

Only the public JSON-RPC handshake is implemented: ``initialize``,
``notifications/initialized``, ``tools/list`` and ``tools/call``. Streamable
HTTP responses may be plain ``application/json`` or a single SSE stream
carrying a ``data:`` JSON message. The legacy ``sse`` transport opens a GET
event stream, waits for the ``endpoint`` event and exchanges JSON-RPC messages
through the announced POST endpoint while reading responses from the stream.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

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
    """MCP client bound to one server endpoint (Streamable HTTP or SSE)."""

    endpoint: str
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = 10.0
    client: httpx.AsyncClient | None = None
    session_id: str | None = None
    transport: str = "streamable_http"
    _next_id: int = 0
    _initialized: bool = False
    _message_endpoint: str | None = None
    _sse_cm: Any = None
    _sse_response: Any = None
    _sse_task: asyncio.Task[None] | None = None
    _sse_queue: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    _sse_ready: asyncio.Event = field(default_factory=asyncio.Event)
    _sse_error: BaseException | None = None
    _owned_client: httpx.AsyncClient | None = None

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

    @staticmethod
    def _unwrap(body: dict[str, Any], method: str) -> Any:
        if "error" in body and body["error"] is not None:
            error = body["error"]
            if isinstance(error, dict):
                raise MCPError(
                    f"MCP error {error.get('code')}: {error.get('message')} ({method})"
                )
            raise MCPError(f"MCP error: {error}")
        return body.get("result")

    # -- SSE legacy transport ---------------------------------------------

    async def _ensure_sse(self) -> None:
        if self._message_endpoint is not None:
            return
        if self._sse_task is not None:
            await asyncio.wait_for(self._sse_ready.wait(), timeout=self.timeout)
            if self._message_endpoint is None:
                raise MCPError(
                    f"MCP SSE handshake failed: {self._sse_error or 'no endpoint event'}"
                )
            return
        http_client = self.client
        if http_client is None:
            if self._owned_client is None:
                self._owned_client = httpx.AsyncClient(timeout=self.timeout)
            http_client = self._owned_client
        headers = {"Accept": "text/event-stream", **self.headers}
        cm = http_client.stream("GET", self.endpoint, headers=headers, timeout=None)
        try:
            response = await cm.__aenter__()
        except httpx.HTTPError as exc:
            raise MCPError(f"MCP SSE connect failed: {exc}") from exc
        if response.status_code >= 400:
            await cm.__aexit__(None, None, None)
            raise MCPError(f"MCP SSE HTTP error {response.status_code}")
        self._sse_cm = cm
        self._sse_response = response
        self._sse_task = asyncio.create_task(self._read_sse(response))
        try:
            await asyncio.wait_for(self._sse_ready.wait(), timeout=self.timeout)
        except TimeoutError:
            await self.aclose()
            raise MCPError("MCP SSE endpoint event timed out") from None
        if self._message_endpoint is None:
            error = self._sse_error
            await self.aclose()
            raise MCPError(f"MCP SSE handshake failed: {error or 'no endpoint event'}")

    async def _dispatch_sse(self, event: str | None, data_lines: list[str]) -> None:
        if not data_lines:
            return
        data = "\n".join(data_lines)
        if event == "endpoint" and self._message_endpoint is None:
            target = data.strip()
            if target:
                self._message_endpoint = urljoin(self.endpoint, target)
            self._sse_ready.set()
            return
        try:
            parsed = json.loads(data)
        except json.JSONDecodeError:
            return
        if isinstance(parsed, dict):
            self._sse_queue.put_nowait(parsed)

    async def _read_sse(self, response: httpx.Response) -> None:
        event: str | None = None
        data_lines: list[str] = []
        try:
            async for raw_line in response.aiter_lines():
                line = raw_line.rstrip("\r")
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event = line[len("event:") :].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[len("data:") :].lstrip())
                elif line == "":
                    await self._dispatch_sse(event, data_lines)
                    event = None
                    data_lines = []
            if data_lines:
                await self._dispatch_sse(event, data_lines)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced via _sse_error
            self._sse_error = exc
        finally:
            if not self._sse_ready.is_set():
                if self._sse_error is None:
                    self._sse_error = MCPError("MCP SSE stream closed before endpoint event")
                self._sse_ready.set()

    async def _sse_rpc(self, method: str, payload: dict[str, Any]) -> Any:
        await self._ensure_sse()
        target = self._message_endpoint
        if target is None:
            raise MCPError("MCP SSE endpoint is not ready")
        headers = self._request_headers()
        http_client = self.client or self._owned_client
        if http_client is None:
            raise MCPError("MCP SSE client is closed")
        try:
            response = await http_client.post(
                target, headers=headers, json=payload, timeout=self.timeout
            )
        except httpx.HTTPError as exc:
            raise MCPError(f"MCP SSE POST failed for {method}: {exc}") from exc
        if response.status_code >= 400:
            raise MCPError(f"MCP HTTP error {response.status_code} for {method}")
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self.session_id = session_id
        if response.content:
            try:
                body = self._parse_body(response)
            except MCPError:
                body = None
            if body is not None and body.get("id") == payload.get("id"):
                return self._unwrap(body, method)
        request_id = payload.get("id")
        if request_id is None:
            return None
        deadline = asyncio.get_running_loop().time() + self.timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise MCPError(f"MCP SSE response timed out for {method}")
            try:
                message = await asyncio.wait_for(self._sse_queue.get(), timeout=remaining)
            except TimeoutError:
                raise MCPError(f"MCP SSE response timed out for {method}") from None
            if message.get("id") == request_id:
                return self._unwrap(message, method)

    # -- JSON-RPC ------------------------------------------------------------

    async def _rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._next_request_id(),
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        if self.transport == "sse":
            return await self._sse_rpc(method, payload)
        response = await self._post(payload)
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self.session_id = session_id
        if response.status_code >= 400:
            raise MCPError(f"MCP HTTP error {response.status_code} for {method}")
        body = self._parse_body(response)
        return self._unwrap(body, method)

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
        if self.transport == "sse":
            await self._ensure_sse()
            target = self._message_endpoint
            if target is None:
                raise MCPError("MCP SSE endpoint is not ready")
            http_client = self.client or self._owned_client
            if http_client is None:
                raise MCPError("MCP SSE client is closed")
            try:
                response = await http_client.post(
                    target, headers=self._request_headers(), json=payload, timeout=self.timeout
                )
            except httpx.HTTPError as exc:
                raise MCPError(f"MCP notification {method} failed: {exc}") from exc
        else:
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

    async def aclose(self) -> None:
        task = self._sse_task
        self._sse_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        cm = self._sse_cm
        self._sse_cm = None
        self._sse_response = None
        if cm is not None:
            try:
                await cm.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
        owned = self._owned_client
        self._owned_client = None
        if owned is not None:
            await owned.aclose()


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
