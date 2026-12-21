"""Built-in tool catalog endpoints: listing, call stats and workspace overrides."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select

from app.api.deps import get_client_ip, get_engine, require_permission
from app.core.envelope import envelope
from app.core.errors import BadRequestError, NotFoundError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import CheckpointNodeType
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.extensions import BuiltinToolOverride
from app.domain.schemas import (
    BuiltinToolOut,
    BuiltinToolUpdate,
    Envelope,
)
from app.domain.services.audit_service import record_audit
from app.engine.builtin_tools import BuiltinToolInfo, catalog_builtin_tools

router = APIRouter(
    prefix="/workspaces/{workspace_id}/builtin-tools", tags=["builtin-tools"]
)

_READ = Depends(require_permission(Permission.WORKSPACE_READ))
_WRITE = Depends(require_permission(Permission.WORKSPACE_UPDATE))


def _catalog(request: Request) -> list[BuiltinToolInfo]:
    engine = get_engine(request)
    return catalog_builtin_tools(engine.tools)


def _find_tool(request: Request, name: str) -> BuiltinToolInfo:
    for info in _catalog(request):
        if info.name == name:
            return info
    raise NotFoundError("Built-in tool not found")


async def _call_counts(
    ctx: WorkspaceContext,
) -> dict[str, int]:
    tool_expr = CheckpointNode.payload.op("->>")("tool")
    rows = (
        await ctx.session.execute(
            select(tool_expr, func.count())
            .select_from(CheckpointNode)
            .join(Engagement, Engagement.id == CheckpointNode.engagement_id)
            .where(
                Engagement.workspace_id == ctx.workspace_id,
                CheckpointNode.node_type == CheckpointNodeType.TOOL_CALL,
                tool_expr.is_not(None),
            )
            .group_by(tool_expr)
        )
    ).all()
    counts: dict[str, int] = {}
    for row in rows:
        name = row[0]
        if name:
            counts[str(name)] = int(row[1])
    return counts


async def _overrides(ctx: WorkspaceContext) -> dict[str, BuiltinToolOverride]:
    rows = (
        (
            await ctx.session.execute(
                select(BuiltinToolOverride).where(
                    BuiltinToolOverride.workspace_id == ctx.workspace_id
                )
            )
        )
        .scalars()
        .all()
    )
    return {row.tool_name: row for row in rows}


def _serialize(
    info: BuiltinToolInfo,
    override: BuiltinToolOverride | None,
    call_count: int,
) -> dict[str, Any]:
    return BuiltinToolOut(
        name=info.name,
        display_name=info.display_name,
        description=info.description,
        category=info.category,
        bound_roles=list(info.bound_roles),
        requires_active_mode=info.requires_active_mode,
        parameters_schema=info.parameters_schema,
        call_count=call_count,
        is_enabled=override.is_enabled if override is not None else True,
        custom_prompt=override.custom_prompt if override is not None else None,
        is_core=info.is_core,
    ).model_dump(mode="json")


def _override_audit(
    info: BuiltinToolInfo, override: BuiltinToolOverride | None
) -> dict[str, Any]:
    return {
        "tool_name": info.name,
        "is_enabled": override.is_enabled if override is not None else True,
        "custom_prompt": override.custom_prompt if override is not None else None,
    }


@router.get("", responses={200: {"model": Envelope[list[BuiltinToolOut]]}})
async def list_builtin_tools(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    del workspace_id
    counts = await _call_counts(ctx)
    overrides = await _overrides(ctx)
    items = [
        _serialize(info, overrides.get(info.name), counts.get(info.name, 0))
        for info in _catalog(request)
    ]
    return envelope(items, get_request_id(request))


@router.patch("/{tool_name}", responses={200: {"model": Envelope[BuiltinToolOut]}})
async def update_builtin_tool(
    tool_name: str,
    payload: BuiltinToolUpdate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    info = _find_tool(request, tool_name)
    counters = await _call_counts(ctx)
    call_count = counters.get(info.name, 0)
    override = await ctx.session.scalar(
        select(BuiltinToolOverride).where(
            BuiltinToolOverride.workspace_id == ctx.workspace_id,
            BuiltinToolOverride.tool_name == info.name,
        )
    )
    before = _override_audit(info, override)
    if payload.reset_to_default:
        if override is not None:
            await ctx.session.delete(override)
            await ctx.session.flush()
            override = None
        await record_audit(
            ctx.session,
            workspace_id=ctx.workspace_id,
            actor_user_id=ctx.user.id,
            actor_ip=get_client_ip(request),
            action="builtin_tool.reset",
            resource_type="builtin_tool",
            resource_id=info.name,
            before=before,
            after={"tool_name": info.name, "is_enabled": True, "custom_prompt": None},
        )
        return envelope(
            _serialize(info, None, call_count), get_request_id(request)
        )

    if payload.is_enabled is False and info.is_core:
        raise BadRequestError("核心内置工具不支持停用，仅支持配置调用提示词")
    if override is None:
        override = BuiltinToolOverride(
            workspace_id=ctx.workspace_id,
            tool_name=info.name,
            is_enabled=True,
            custom_prompt=None,
        )
        ctx.session.add(override)
    if payload.is_enabled is not None:
        override.is_enabled = bool(payload.is_enabled)
    if "custom_prompt" in payload.model_fields_set:
        raw = payload.custom_prompt
        cleaned = raw.strip() if isinstance(raw, str) else ""
        override.custom_prompt = cleaned[:2000] if cleaned else None
    await ctx.session.flush()
    await ctx.session.refresh(override)
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="builtin_tool.updated",
        resource_type="builtin_tool",
        resource_id=info.name,
        before=before,
        after=_override_audit(info, override),
    )
    return envelope(
        _serialize(info, override, call_count), get_request_id(request)
    )


@router.delete("/{tool_name}", responses={200: {"model": Envelope[BuiltinToolOut]}})
async def reset_builtin_tool(
    tool_name: str,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    info = _find_tool(request, tool_name)
    counters = await _call_counts(ctx)
    call_count = counters.get(info.name, 0)
    override = await ctx.session.scalar(
        select(BuiltinToolOverride).where(
            BuiltinToolOverride.workspace_id == ctx.workspace_id,
            BuiltinToolOverride.tool_name == info.name,
        )
    )
    before = _override_audit(info, override)
    if override is not None:
        await ctx.session.delete(override)
        await ctx.session.flush()
        override = None
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="builtin_tool.reset",
        resource_type="builtin_tool",
        resource_id=info.name,
        before=before,
        after={"tool_name": info.name, "is_enabled": True, "custom_prompt": None},
    )
    return envelope(_serialize(info, None, call_count), get_request_id(request))
