"""Workspace membership management endpoints (RBAC role assignment)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import get_client_ip, require_permission
from app.core.envelope import envelope
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.schemas import Envelope, MemberAdd, MemberOut, MemberUpdate
from app.domain.services import member_service

router = APIRouter(prefix="/workspaces/{workspace_id}/members", tags=["members"])

_READ = Depends(require_permission(Permission.MEMBER_READ))
_MANAGE = Depends(require_permission(Permission.WORKSPACE_MANAGE_MEMBERS))


def _member_payload(member: Any, user: Any) -> dict[str, Any]:
    return MemberOut(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=member.role,
        created_at=member.created_at,
    ).model_dump(mode="json")


@router.get("", responses={200: {"model": Envelope[list[MemberOut]]}})
async def list_members(
    request: Request, ctx: WorkspaceContext = _READ
) -> dict[str, Any]:
    rows = await member_service.list_members(ctx.session, ctx.workspace_id)
    items = [_member_payload(member, user) for member, user in rows]
    return envelope(items, get_request_id(request))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[MemberOut]}},
)
async def add_member(
    payload: MemberAdd,
    request: Request,
    ctx: WorkspaceContext = _MANAGE,
) -> dict[str, Any]:
    member, user = await member_service.add_member(
        ctx.session,
        ctx=ctx,
        email=str(payload.email),
        role=payload.role,
        actor_ip=get_client_ip(request),
    )
    return envelope(_member_payload(member, user), get_request_id(request))


@router.patch("/{user_id}", responses={200: {"model": Envelope[MemberOut]}})
async def update_member(
    user_id: uuid.UUID,
    payload: MemberUpdate,
    request: Request,
    ctx: WorkspaceContext = _MANAGE,
) -> dict[str, Any]:
    member, user = await member_service.update_member_role(
        ctx.session,
        ctx=ctx,
        target_user_id=user_id,
        new_role=payload.role,
        actor_ip=get_client_ip(request),
    )
    return envelope(_member_payload(member, user), get_request_id(request))


@router.delete("/{user_id}")
async def remove_member(
    user_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _MANAGE,
) -> dict[str, Any]:
    await member_service.remove_member(
        ctx.session,
        ctx=ctx,
        target_user_id=user_id,
        actor_ip=get_client_ip(request),
    )
    return envelope(
        {"user_id": str(user_id), "removed": True}, get_request_id(request)
    )
