"""Custom sandbox tool definitions: workspace CRUD with template validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select

from app.api.deps import get_client_ip, require_permission
from app.core.envelope import envelope
from app.core.errors import ConflictError, NotFoundError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.models.extensions import CustomTool
from app.domain.schemas import (
    CustomToolCreate,
    CustomToolOut,
    CustomToolUpdate,
    Envelope,
)
from app.domain.services.audit_service import record_audit
from app.engine.custom_tools import validate_custom_tool_definition

router = APIRouter(prefix="/workspaces/{workspace_id}/custom-tools", tags=["custom-tools"])

_READ = Depends(require_permission(Permission.WORKSPACE_READ))
_WRITE = Depends(require_permission(Permission.EXTENSION_MANAGE))


async def _get_tool(ctx: WorkspaceContext, tool_id: uuid.UUID) -> CustomTool:
    tool = await ctx.session.scalar(
        select(CustomTool).where(
            CustomTool.id == tool_id,
            CustomTool.workspace_id == ctx.workspace_id,
            CustomTool.deleted_at.is_(None),
        )
    )
    if tool is None:
        raise NotFoundError("Custom tool not found")
    return tool


async def _ensure_unique_name(
    ctx: WorkspaceContext, name: str, *, exclude_id: uuid.UUID | None = None
) -> None:
    stmt = select(CustomTool.id).where(
        CustomTool.workspace_id == ctx.workspace_id,
        CustomTool.name == name,
        CustomTool.deleted_at.is_(None),
    )
    if exclude_id is not None:
        stmt = stmt.where(CustomTool.id != exclude_id)
    if await ctx.session.scalar(stmt) is not None:
        raise ConflictError(f"自定义工具名称 {name!r} 已存在")


def _audit_view(tool: CustomTool) -> dict[str, Any]:
    return {
        "name": tool.name,
        "description": tool.description,
        "command_template": tool.command_template,
        "requires_active_mode": tool.requires_active_mode,
        "is_enabled": tool.is_enabled,
        "parameters_schema": tool.parameters_schema,
    }


@router.get("", responses={200: {"model": Envelope[list[CustomToolOut]]}})
async def list_custom_tools(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    del workspace_id
    rows = (
        (
            await ctx.session.execute(
                select(CustomTool)
                .where(
                    CustomTool.workspace_id == ctx.workspace_id,
                    CustomTool.deleted_at.is_(None),
                )
                .order_by(CustomTool.created_at.desc(), CustomTool.id.desc())
            )
        )
        .scalars()
        .all()
    )
    items = [CustomToolOut.model_validate(row).model_dump(mode="json") for row in rows]
    return envelope(items, get_request_id(request))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[CustomToolOut]}},
)
async def create_custom_tool(
    payload: CustomToolCreate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    name = payload.name.strip()
    schema, _placeholders = validate_custom_tool_definition(
        name=name,
        schema=payload.parameters_schema,
        command_template=payload.command_template,
    )
    await _ensure_unique_name(ctx, name)
    tool = CustomTool(
        workspace_id=ctx.workspace_id,
        name=name,
        description=payload.description.strip(),
        parameters_schema=schema,
        command_template=payload.command_template.strip(),
        requires_active_mode=payload.requires_active_mode,
        is_enabled=payload.is_enabled,
    )
    ctx.session.add(tool)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="custom_tool.created",
        resource_type="custom_tool",
        resource_id=str(tool.id),
        after=_audit_view(tool),
    )
    return envelope(
        CustomToolOut.model_validate(tool).model_dump(mode="json"), get_request_id(request)
    )


@router.get("/{tool_id}", responses={200: {"model": Envelope[CustomToolOut]}})
async def get_custom_tool(
    tool_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    tool = await _get_tool(ctx, tool_id)
    return envelope(
        CustomToolOut.model_validate(tool).model_dump(mode="json"), get_request_id(request)
    )


@router.patch("/{tool_id}", responses={200: {"model": Envelope[CustomToolOut]}})
async def update_custom_tool(
    tool_id: uuid.UUID,
    payload: CustomToolUpdate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    tool = await _get_tool(ctx, tool_id)
    before = _audit_view(tool)
    changes = payload.model_dump(exclude_unset=True)
    new_name = tool.name
    if "name" in changes and changes["name"] is not None:
        new_name = str(changes["name"]).strip()
    new_schema = (
        changes["parameters_schema"]
        if "parameters_schema" in changes and changes["parameters_schema"] is not None
        else tool.parameters_schema
    )
    new_template = (
        changes["command_template"]
        if "command_template" in changes and changes["command_template"] is not None
        else tool.command_template
    )
    validated_schema, _placeholders = validate_custom_tool_definition(
        name=new_name, schema=dict(new_schema), command_template=str(new_template)
    )
    if new_name != tool.name:
        await _ensure_unique_name(ctx, new_name, exclude_id=tool.id)
        tool.name = new_name
    if "description" in changes and changes["description"] is not None:
        tool.description = str(changes["description"]).strip()
    tool.parameters_schema = validated_schema
    tool.command_template = str(new_template).strip()
    if "requires_active_mode" in changes and changes["requires_active_mode"] is not None:
        tool.requires_active_mode = bool(changes["requires_active_mode"])
    if "is_enabled" in changes and changes["is_enabled"] is not None:
        tool.is_enabled = bool(changes["is_enabled"])
    await ctx.session.flush()
    await ctx.session.refresh(tool)
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="custom_tool.updated",
        resource_type="custom_tool",
        resource_id=str(tool.id),
        before=before,
        after=_audit_view(tool),
    )
    return envelope(
        CustomToolOut.model_validate(tool).model_dump(mode="json"), get_request_id(request)
    )


@router.delete("/{tool_id}")
async def delete_custom_tool(
    tool_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    tool = await _get_tool(ctx, tool_id)
    tool.deleted_at = datetime.now(UTC)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="custom_tool.deleted",
        resource_type="custom_tool",
        resource_id=str(tool.id),
        after={"name": tool.name},
    )
    return envelope({"id": str(tool.id), "deleted": True}, get_request_id(request))
