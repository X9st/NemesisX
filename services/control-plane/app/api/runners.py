"""Runner fleet endpoints: node listing and bootstrap token issuance."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CurrentUser,
    DbSession,
    get_client_ip,
    get_engine,
    require_permission,
)
from app.core.envelope import envelope
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.rbac import Permission, has_permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import RunnerStatus
from app.domain.models.identity import User
from app.domain.models.infra import RunnerNode
from app.domain.schemas import (
    Envelope,
    RunnerOut,
    RunnerTokenOut,
    RunnerTokenRequest,
    RunnerUpdate,
)
from app.domain.services.audit_service import record_audit
from app.domain.services.runner_token_service import create_bootstrap_token
from app.domain.services.workspace_service import resolve_workspace_role

workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/runners", tags=["runners"]
)
token_router = APIRouter(
    prefix="/workspaces/{workspace_id}/runner-tokens", tags=["runners"]
)
router = APIRouter(prefix="/runners", tags=["runners"])


@workspace_router.get("", responses={200: {"model": Envelope[list[RunnerOut]]}})
async def list_runners(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    del workspace_id
    engine = get_engine(request)
    rows = (
        (
            await ctx.session.execute(
                select(RunnerNode)
                .where(
                    or_(
                        RunnerNode.workspace_id == ctx.workspace_id,
                        RunnerNode.workspace_id.is_(None),
                    )
                )
                .order_by(RunnerNode.created_at.desc())
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    hub = engine.hub
    items = [_runner_payload(row, hub) for row in rows]
    return envelope(items, get_request_id(request))


def _runner_payload(row: RunnerNode, hub: Any) -> dict[str, Any]:
    online = bool(hub is not None and hub.is_online(str(row.id)))
    return RunnerOut(
        id=row.id,
        workspace_id=row.workspace_id,
        name=row.name,
        labels=dict(row.labels or {}),
        status=row.status,
        online=online,
        metrics=dict(row.metrics or {}),
        last_heartbeat_at=row.last_heartbeat_at,
        created_at=row.created_at,
    ).model_dump(mode="json")


async def _authorize_runner_write(
    session: AsyncSession,
    node: RunnerNode,
    current_user: User,
) -> None:
    if node.workspace_id is None:
        if not current_user.is_system_admin:
            raise NotFoundError("Runner not found")
        return
    role = await resolve_workspace_role(session, current_user, node.workspace_id)
    if role is None:
        raise NotFoundError("Runner not found")
    if not has_permission(role, Permission.ENGAGEMENT_CREATE_AND_RUN):
        raise ForbiddenError(
            f"Role {role.value} is not allowed to perform 'engagement:create_and_run'"
        )


@router.patch("/{runner_id}", responses={200: {"model": Envelope[RunnerOut]}})
async def update_runner(
    runner_id: uuid.UUID,
    payload: RunnerUpdate,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    node = await session.get(RunnerNode, runner_id)
    if node is None:
        raise NotFoundError("Runner not found")
    await _authorize_runner_write(session, node, current_user)
    changes = payload.model_dump(exclude_unset=True)
    before = {"name": node.name, "labels": dict(node.labels or {})}
    if "name" in changes and changes["name"] is not None:
        cleaned = str(changes["name"]).strip()
        if not cleaned:
            raise UnprocessableError("节点名称不能为空")
        node.name = cleaned
    if "labels" in changes and changes["labels"] is not None:
        node.labels = {
            str(key): str(value)
            for key, value in dict(changes["labels"]).items()
            if str(key).strip()
        }
    await session.flush()
    await session.refresh(node)
    await record_audit(
        session,
        workspace_id=node.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="runner.updated",
        resource_type="runner_node",
        resource_id=str(node.id),
        before=before,
        after={"name": node.name, "labels": dict(node.labels or {})},
    )
    hub = get_engine(request).hub
    return envelope(_runner_payload(node, hub), get_request_id(request))


@token_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[RunnerTokenOut]}},
)
async def create_runner_token(
    workspace_id: uuid.UUID,
    payload: RunnerTokenRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(
        require_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    del workspace_id
    plaintext, row = await create_bootstrap_token(
        ctx.session,
        workspace_id=ctx.workspace_id,
        ttl_minutes=payload.ttl_minutes,
        preset_labels=dict(payload.preset_labels),
        created_by_user_id=ctx.user.id,
    )
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="runner.token.created",
        resource_type="runner_bootstrap_token",
        resource_id=str(row.id),
        after={
            "expires_at": row.expires_at.isoformat(),
            "preset_labels": dict(row.preset_labels or {}),
        },
    )
    result = RunnerTokenOut(token=plaintext, expires_at=row.expires_at)
    return envelope(result.model_dump(mode="json"), get_request_id(request))


@router.delete("/{runner_id}", responses={200: {"model": Envelope[dict[str, str]]}})
async def delete_runner(
    runner_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    """Remove an offline scan node (online nodes must disconnect first)."""
    node = await session.get(RunnerNode, runner_id)
    if node is None:
        raise NotFoundError("Runner not found")
    if node.workspace_id is None:
        if not current_user.is_system_admin:
            raise NotFoundError("Runner not found")
    else:
        role = await resolve_workspace_role(session, current_user, node.workspace_id)
        if role is None:
            raise NotFoundError("Runner not found")
        if not has_permission(role, Permission.ENGAGEMENT_CREATE_AND_RUN):
            raise ForbiddenError(
                f"Role {role.value} is not allowed to perform 'engagement:create_and_run'"
            )
    hub = get_engine(request).hub
    online = bool(hub is not None and hub.is_online(str(node.id)))
    if online or node.status is not RunnerStatus.OFFLINE:
        raise ConflictError("Only offline scan nodes can be removed")
    workspace_id = node.workspace_id
    snapshot = {
        "name": node.name,
        "labels": dict(node.labels or {}),
        "workspace_id": str(workspace_id) if workspace_id is not None else None,
    }
    await session.delete(node)
    await session.flush()
    await record_audit(
        session,
        workspace_id=workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="runner.removed",
        resource_type="runner_node",
        resource_id=str(runner_id),
        after=snapshot,
    )
    return envelope({"id": str(runner_id), "deleted": True}, get_request_id(request))
