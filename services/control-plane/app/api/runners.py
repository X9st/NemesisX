"""Runner fleet endpoints: node listing and bootstrap token issuance."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import or_, select

from app.api.deps import get_client_ip, get_engine, require_permission
from app.core.envelope import envelope
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.models.infra import RunnerNode
from app.domain.schemas import (
    Envelope,
    RunnerOut,
    RunnerTokenOut,
    RunnerTokenRequest,
)
from app.domain.services.audit_service import record_audit
from app.domain.services.runner_token_service import create_bootstrap_token

workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/runners", tags=["runners"]
)
token_router = APIRouter(
    prefix="/workspaces/{workspace_id}/runner-tokens", tags=["runners"]
)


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
    items = []
    for row in rows:
        online = bool(hub is not None and hub.is_online(str(row.id)))
        out = RunnerOut(
            id=row.id,
            workspace_id=row.workspace_id,
            name=row.name,
            labels=dict(row.labels or {}),
            status=row.status,
            online=online,
            metrics=dict(row.metrics or {}),
            last_heartbeat_at=row.last_heartbeat_at,
            created_at=row.created_at,
        )
        items.append(out.model_dump(mode="json"))
    return envelope(items, get_request_id(request))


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
