"""MCP server management endpoints: CRUD and tool discovery sync."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select

from app.api.deps import get_client_ip, require_permission
from app.core.envelope import envelope
from app.core.errors import BadGatewayError, BadRequestError, NotFoundError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import McpServerStatus, SecretType
from app.domain.models.extensions import McpServer
from app.domain.models.identity import SecretVault
from app.domain.schemas import (
    Envelope,
    McpServerCreate,
    McpServerOut,
    McpServerUpdate,
)
from app.domain.services import vault_service
from app.domain.services.audit_service import record_audit
from app.engine.mcp_service import (
    fetch_server_tools,
    resolve_secret_token,
    validate_mcp_endpoint,
    validate_mcp_url_format,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/mcp-servers", tags=["mcp-servers"])

_READ = Depends(require_permission(Permission.WORKSPACE_READ))
_WRITE = Depends(require_permission(Permission.EXTENSION_MANAGE))


async def _get_server(ctx: WorkspaceContext, server_id: uuid.UUID) -> McpServer:
    server = await ctx.session.scalar(
        select(McpServer).where(
            McpServer.id == server_id,
            McpServer.workspace_id == ctx.workspace_id,
            McpServer.deleted_at.is_(None),
        )
    )
    if server is None:
        raise NotFoundError("MCP server not found")
    return server


async def _validate_secret(
    ctx: WorkspaceContext, secret_id: uuid.UUID | None
) -> uuid.UUID | None:
    if secret_id is None:
        return None
    exists = await ctx.session.scalar(
        select(SecretVault.id).where(
            SecretVault.id == secret_id,
            SecretVault.workspace_id == ctx.workspace_id,
            SecretVault.deleted_at.is_(None),
        )
    )
    if exists is None:
        raise BadRequestError("secret_id does not reference a secret in this workspace")
    return secret_id


async def _store_inline_token(
    ctx: WorkspaceContext, *, server_name: str, token: str, actor_ip: str | None
) -> uuid.UUID:
    secret = await vault_service.create_secret(
        ctx.session,
        ctx=ctx,
        name=f"{server_name.strip() or 'MCP'} · Token"[:160],
        secret_type=SecretType.MCP_TOKEN,
        payload={"token": token},
        metadata={"provider": "mcp"},
        actor_ip=actor_ip,
    )
    return secret.id


def _audit_view(server: McpServer) -> dict[str, Any]:
    return {
        "name": server.name,
        "description": server.description,
        "transport": server.transport.value,
        "endpoint_url": server.endpoint_url,
        "secret_id": str(server.secret_id) if server.secret_id else None,
        "is_enabled": server.is_enabled,
        "status": server.status.value,
        "tool_count": len(server.cached_tools or []),
    }


@router.get("", responses={200: {"model": Envelope[list[McpServerOut]]}})
async def list_mcp_servers(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    del workspace_id
    rows = (
        (
            await ctx.session.execute(
                select(McpServer)
                .where(
                    McpServer.workspace_id == ctx.workspace_id,
                    McpServer.deleted_at.is_(None),
                )
                .order_by(McpServer.created_at.desc(), McpServer.id.desc())
            )
        )
        .scalars()
        .all()
    )
    items = [McpServerOut.model_validate(row).model_dump(mode="json") for row in rows]
    return envelope(items, get_request_id(request))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[McpServerOut]}},
)
async def create_mcp_server(
    payload: McpServerCreate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    endpoint_url = validate_mcp_url_format(payload.endpoint_url)
    actor_ip = get_client_ip(request)
    secret_id = await _validate_secret(ctx, payload.secret_id)
    inline_key = (payload.api_key or "").strip()
    if inline_key:
        secret_id = await _store_inline_token(
            ctx, server_name=payload.name, token=inline_key, actor_ip=actor_ip
        )
    server = McpServer(
        workspace_id=ctx.workspace_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        transport=payload.transport,
        endpoint_url=endpoint_url,
        secret_id=secret_id,
        is_enabled=payload.is_enabled,
        cached_tools=[],
        status=McpServerStatus.UNKNOWN,
    )
    ctx.session.add(server)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="mcp_server.created",
        resource_type="mcp_server",
        resource_id=str(server.id),
        after=_audit_view(server),
    )
    return envelope(
        McpServerOut.model_validate(server).model_dump(mode="json"), get_request_id(request)
    )


@router.get("/{server_id}", responses={200: {"model": Envelope[McpServerOut]}})
async def get_mcp_server(
    server_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    server = await _get_server(ctx, server_id)
    return envelope(
        McpServerOut.model_validate(server).model_dump(mode="json"), get_request_id(request)
    )


@router.patch("/{server_id}", responses={200: {"model": Envelope[McpServerOut]}})
async def update_mcp_server(
    server_id: uuid.UUID,
    payload: McpServerUpdate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    server = await _get_server(ctx, server_id)
    before = _audit_view(server)
    changes = payload.model_dump(exclude_unset=True)
    actor_ip = get_client_ip(request)
    if "endpoint_url" in changes and changes["endpoint_url"] is not None:
        server.endpoint_url = validate_mcp_url_format(str(changes["endpoint_url"]))
        server.status = McpServerStatus.UNKNOWN
        server.cached_tools = []
        server.last_synced_at = None
    if "transport" in changes and payload.transport is not None:
        server.transport = payload.transport
        server.status = McpServerStatus.UNKNOWN
        server.cached_tools = []
        server.last_synced_at = None
    if "name" in changes and changes["name"] is not None:
        server.name = str(changes["name"]).strip()
    if "description" in changes and changes["description"] is not None:
        server.description = str(changes["description"]).strip()
    if "is_enabled" in changes and changes["is_enabled"] is not None:
        server.is_enabled = bool(changes["is_enabled"])
    inline_key = (payload.api_key or "").strip()
    if inline_key:
        server.secret_id = await _store_inline_token(
            ctx, server_name=server.name, token=inline_key, actor_ip=actor_ip
        )
    elif "secret_id" in changes:
        server.secret_id = await _validate_secret(ctx, payload.secret_id)
    await ctx.session.flush()
    await ctx.session.refresh(server)
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="mcp_server.updated",
        resource_type="mcp_server",
        resource_id=str(server.id),
        before=before,
        after=_audit_view(server),
    )
    return envelope(
        McpServerOut.model_validate(server).model_dump(mode="json"), get_request_id(request)
    )


@router.delete("/{server_id}")
async def delete_mcp_server(
    server_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    server = await _get_server(ctx, server_id)
    server.deleted_at = datetime.now(UTC)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="mcp_server.deleted",
        resource_type="mcp_server",
        resource_id=str(server.id),
        after={"name": server.name},
    )
    return envelope({"id": str(server.id), "deleted": True}, get_request_id(request))


@router.post("/{server_id}/sync", responses={200: {"model": Envelope[McpServerOut]}})
async def sync_mcp_server(
    server_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    server = await _get_server(ctx, server_id)
    endpoint_url = await validate_mcp_endpoint(server.endpoint_url)
    token = await resolve_secret_token(ctx.session, server.secret_id)
    try:
        tools, latency_ms = await fetch_server_tools(
            endpoint_url=endpoint_url,
            transport=server.transport.value,
            token=token,
        )
    except Exception as exc:  # noqa: BLE001 - MCP errors surfaced as 502
        server.status = McpServerStatus.ERROR
        await record_audit(
            ctx.session,
            workspace_id=ctx.workspace_id,
            actor_user_id=ctx.user.id,
            actor_ip=get_client_ip(request),
            action="mcp_server.sync_failed",
            resource_type="mcp_server",
            resource_id=str(server.id),
            after={"name": server.name, "error": str(exc)[:300]},
        )
        await ctx.session.commit()
        raise BadGatewayError(f"MCP 连接或工具同步失败：{str(exc)[:300]}") from exc
    server.cached_tools = tools
    server.last_synced_at = datetime.now(UTC)
    server.status = McpServerStatus.CONNECTED
    await ctx.session.flush()
    await ctx.session.refresh(server)
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="mcp_server.synced",
        resource_type="mcp_server",
        resource_id=str(server.id),
        after={
            "name": server.name,
            "status": server.status.value,
            "tool_count": len(tools),
            "latency_ms": latency_ms,
            "tool_names": [str(item.get("name")) for item in tools[:50]],
        },
    )
    return envelope(
        McpServerOut.model_validate(server).model_dump(mode="json"), get_request_id(request)
    )
