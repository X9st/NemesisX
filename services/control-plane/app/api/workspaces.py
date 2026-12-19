"""Workspace CRUD endpoints guarded by tenant RBAC."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import CurrentUser, DbSession, get_client_ip, require_permission
from app.core.envelope import envelope
from app.core.errors import BadRequestError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import WorkspaceRole
from app.domain.schemas import (
    Envelope,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceUpdate,
)
from app.domain.services import workspace_service

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _workspace_payload(workspace: Any, role: str | None) -> dict[str, Any]:
    out = WorkspaceOut.model_validate(workspace).model_copy(update={"role": role})
    return out.model_dump(mode="json")


@router.get("", responses={200: {"model": Envelope[list[WorkspaceOut]]}})
async def list_workspaces(
    request: Request, current_user: CurrentUser, session: DbSession
) -> dict[str, Any]:
    rows = await workspace_service.list_workspaces_for_user(session, current_user)
    items = [_workspace_payload(workspace, role) for workspace, role in rows]
    return envelope(items, get_request_id(request))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[WorkspaceOut]}},
)
async def create_workspace(
    payload: WorkspaceCreate,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    workspace = await workspace_service.create_workspace(
        session,
        user=current_user,
        name=payload.name,
        slug=payload.slug,
        quota_config=payload.quota_config,
        actor_ip=get_client_ip(request),
    )
    return envelope(
        _workspace_payload(workspace, WorkspaceRole.WORKSPACE_OWNER.value),
        get_request_id(request),
    )


@router.get("/{workspace_id}", responses={200: {"model": Envelope[WorkspaceOut]}})
async def get_workspace(
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    workspace = await workspace_service.get_workspace(ctx.session, ctx.workspace_id)
    return envelope(
        _workspace_payload(workspace, ctx.role.value), get_request_id(request)
    )


@router.patch("/{workspace_id}", responses={200: {"model": Envelope[WorkspaceOut]}})
async def update_workspace(
    payload: WorkspaceUpdate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_UPDATE)),
) -> dict[str, Any]:
    workspace = await workspace_service.update_workspace(
        ctx.session,
        ctx=ctx,
        name=payload.name,
        quota_config=payload.quota_config,
        actor_ip=get_client_ip(request),
    )
    return envelope(
        _workspace_payload(workspace, ctx.role.value), get_request_id(request)
    )


@router.delete("/{workspace_id}")
async def delete_workspace(
    request: Request,
    confirm_name: str | None = Query(default=None),
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_DELETE)),
) -> dict[str, Any]:
    workspace = await workspace_service.get_workspace(ctx.session, ctx.workspace_id)
    if confirm_name is None or confirm_name.strip() != workspace.name:
        raise BadRequestError("请输入完整的工作空间名称以确认删除")
    await workspace_service.delete_workspace(
        ctx.session, ctx=ctx, actor_ip=get_client_ip(request)
    )
    return envelope(
        {"id": str(ctx.workspace_id), "deleted": True}, get_request_id(request)
    )
