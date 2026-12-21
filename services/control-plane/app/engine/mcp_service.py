"""MCP server helpers: SSRF-safe URL validation, token resolution, sync and bridge."""

from __future__ import annotations

import ipaddress
import json
import re
import time
import uuid
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import VaultCryptoError, get_vault_cipher
from app.core.errors import BadRequestError
from app.domain.models.identity import SecretVault
from app.engine.mcp_client import MCPClient, MCPError
from app.engine.tools import PERMISSION_ACTIVE_VERIFY, PERMISSION_READ_ONLY, ToolRegistry, ToolSpec
from app.notify.ssrf import (
    Resolver,
    SSRFError,
    is_forbidden_ip,
    resolve_host_ips,
)

MAX_CACHED_TOOLS = 100
MAX_TOOL_DESCRIPTION = 2000
_ALLOWED_SCHEMES = {"http", "https"}
_DEFAULT_PORTS = {"http": 80, "https": 443}


def validate_mcp_url_format(value: str) -> str:
    """Validate URL syntax; returns the stripped URL."""
    cleaned = value.strip()
    if not cleaned:
        raise BadRequestError("MCP endpoint URL 不能为空")
    if len(cleaned) > 1024:
        raise BadRequestError("MCP endpoint URL 过长")
    try:
        parts = urlsplit(cleaned)
    except ValueError as exc:
        raise BadRequestError("MCP endpoint URL 无法解析") from exc
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise BadRequestError("MCP endpoint URL 仅支持 http:// 或 https://")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise BadRequestError("MCP endpoint URL 不允许内嵌账号或口令，请使用凭证管理保存 Token")
    host = parts.hostname
    if not host or any(ch.isspace() for ch in host) or "\\" in host:
        raise BadRequestError("MCP endpoint URL 主机名无效")
    try:
        port = parts.port
    except ValueError as exc:
        raise BadRequestError("MCP endpoint URL 端口无效") from exc
    if port is not None and not 1 <= port <= 65535:
        raise BadRequestError("MCP endpoint URL 端口超出范围")
    return cleaned


def _normalize_host(host: str) -> str:
    return host.strip().lower().rstrip(".")


def _host_whitelisted(host: str, entries: list[str]) -> bool:
    normalized = _normalize_host(host)
    for raw in entries:
        entry = raw.strip().lower().rstrip(".")
        if not entry:
            continue
        if entry.startswith("*.") and normalized.endswith(entry[1:]):
            return True
        if normalized == entry:
            return True
    return False


def _ip_whitelisted(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address, entries: list[str]
) -> bool:
    for raw in entries:
        entry = raw.strip()
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if ip.version == network.version and ip in network:
            return True
    return False


async def validate_mcp_endpoint(
    url: str,
    *,
    resolver: Resolver | None = None,
    allowed_hosts: list[str] | None = None,
) -> str:
    """Validate MCP URL and enforce the SSRF policy with optional allow-list."""
    cleaned = validate_mcp_url_format(url)
    entries = list(allowed_hosts) if allowed_hosts is not None else list(
        get_settings().mcp_allowed_hosts
    )
    parts = urlsplit(cleaned)
    host = _normalize_host(parts.hostname or "")
    if _host_whitelisted(host, entries):
        return cleaned
    scheme = parts.scheme.lower()
    port = parts.port or _DEFAULT_PORTS[scheme]
    try:
        resolved = await resolve_host_ips(host, port, resolver)
    except SSRFError as exc:
        raise BadRequestError(f"MCP 地址被 SSRF 策略拦截：{exc}") from exc
    for ip_text in resolved:
        try:
            parsed = ipaddress.ip_address(ip_text.strip("[]"))
        except ValueError as exc:
            raise BadRequestError("MCP 地址解析结果无效") from exc
        if is_forbidden_ip(parsed) and not _ip_whitelisted(parsed, entries):
            raise BadRequestError(
                "MCP 地址解析到受限内网/回环地址，已被 SSRF 策略拦截；"
                "如确为受控内网服务，请加入环境变量 MCP_ALLOWED_HOSTS 白名单"
            )
    return cleaned


async def resolve_secret_token(session: AsyncSession, secret_id: uuid.UUID | None) -> str | None:
    """Decrypt a workspace secret into a bearer token (never logged)."""
    if secret_id is None:
        return None
    row = await session.get(SecretVault, secret_id)
    if row is None:
        return None
    try:
        plaintext = get_vault_cipher(get_settings().vault_master_key).decrypt(
            row.encrypted_payload
        )
        payload = json.loads(plaintext)
    except (VaultCryptoError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    for key in ("token", "api_key", "key", "value", "password"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    headers = payload.get("headers")
    if isinstance(headers, dict):
        for key, value in headers.items():
            if str(key).lower() == "authorization" and isinstance(value, str):
                stripped = value.strip()
                if stripped.lower().startswith("bearer "):
                    return stripped[7:].strip()
                return stripped
    return None


def auth_headers(token: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


def create_mcp_client(
    *,
    endpoint_url: str,
    transport: str,
    headers: dict[str, str] | None = None,
    timeout: float | None = None,
) -> MCPClient:
    """Factory indirection so tests can inject a mock MCP client."""
    resolved_timeout = timeout if timeout is not None else get_settings().mcp_timeout_seconds
    return MCPClient(
        endpoint_url,
        headers=dict(headers or {}),
        timeout=resolved_timeout,
        transport=transport,
    )


def sanitize_cached_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize MCP tool descriptors before caching them in the database."""
    sanitized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tool in tools:
        if len(sanitized) >= MAX_CACHED_TOOLS:
            break
        if not isinstance(tool, dict):
            continue
        name = str(tool.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        schema = tool.get("inputSchema")
        annotations = tool.get("annotations")
        sanitized.append(
            {
                "name": name[:160],
                "description": str(tool.get("description") or "")[:MAX_TOOL_DESCRIPTION],
                "inputSchema": schema if isinstance(schema, dict) else {"type": "object"},
                "annotations": annotations if isinstance(annotations, dict) else {},
            }
        )
    return sanitized


async def fetch_server_tools(
    *,
    endpoint_url: str,
    transport: str,
    token: str | None,
    timeout: float | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Connect to an MCP server, run tools/list and return sanitized tools."""
    started = time.monotonic()
    client = create_mcp_client(
        endpoint_url=endpoint_url,
        transport=transport,
        headers=auth_headers(token),
        timeout=timeout,
    )
    try:
        tools = await client.list_tools()
    except MCPError:
        raise
    except Exception as exc:  # noqa: BLE001 - transport errors become MCPError
        raise MCPError(f"MCP 连接失败：{exc}") from exc
    finally:
        await client.aclose()
    latency_ms = int((time.monotonic() - started) * 1000)
    return sanitize_cached_tools(tools), latency_ms


async def call_mcp_tool(
    *,
    endpoint_url: str,
    transport: str,
    token: str | None,
    tool_name: str,
    arguments: dict[str, Any],
    timeout: float | None = None,
) -> Any:
    """Validate endpoint then forward one tools/call request to the MCP server."""
    await validate_mcp_endpoint(endpoint_url)
    client = create_mcp_client(
        endpoint_url=endpoint_url,
        transport=transport,
        headers=auth_headers(token),
        timeout=timeout,
    )
    try:
        return await client.call_tool(tool_name, arguments)
    except MCPError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise MCPError(f"MCP 调用失败：{exc}") from exc
    finally:
        await client.aclose()


def server_tool_slug(name: str, server_id: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", name.strip().lower()).strip("-._")
    return slug or f"server-{server_id[:8]}"


def register_cached_mcp_tools(
    registry: ToolRegistry,
    *,
    server_id: str,
    server_name: str,
    transport: str,
    endpoint_url: str,
    token: str | None,
    tools: list[dict[str, Any]],
    timeout: float = 60.0,
) -> list[ToolSpec]:
    """Register cached MCP tools into a per-engagement ToolRegistry."""
    slug = server_tool_slug(server_name, server_id)
    registered: list[ToolSpec] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        tool_name = str(tool.get("name") or "").strip()
        if not tool_name:
            continue
        annotations = tool.get("annotations")
        read_only = isinstance(annotations, dict) and bool(annotations.get("readOnlyHint"))
        schema = tool.get("inputSchema")
        input_schema = schema if isinstance(schema, dict) else {"type": "object"}
        description = str(tool.get("description") or f"MCP tool {tool_name} from {server_name}")

        async def _call(
            arguments: dict[str, Any],
            *,
            _tool_name: str = tool_name,
            _endpoint: str = endpoint_url,
            _transport: str = transport,
            _token: str | None = token,
            _timeout: float = timeout,
        ) -> Any:
            return await call_mcp_tool(
                endpoint_url=_endpoint,
                transport=_transport,
                token=_token,
                tool_name=_tool_name,
                arguments=arguments,
                timeout=_timeout,
            )

        spec = ToolSpec(
            name=f"mcp.{slug}.{tool_name}",
            description=description,
            input_schema=input_schema,
            permission=PERMISSION_READ_ONLY if read_only else PERMISSION_ACTIVE_VERIFY,
            timeout_seconds=timeout,
            executor="mcp",
            handler=_call,
            metadata={
                "mcp_server_id": server_id,
                "mcp_server": server_name,
                "mcp_server_slug": slug,
                "mcp_tool": tool_name,
                "transport": transport,
            },
        )
        registry.register(spec, replace=True)
        registered.append(spec)
    return registered
