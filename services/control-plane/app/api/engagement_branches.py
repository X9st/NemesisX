"""Exploration branch listing endpoint for the workbench outline."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    require_engagement_permission,
)
from app.core.envelope import envelope
from app.core.errors import ConflictError, NotFoundError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.enums import ExplorationBranchStatus
from app.domain.models.engagement import CheckpointNode
from app.domain.models.exploration import ExplorationBranch
from app.domain.schemas import Envelope, ExplorationBranchOut
from app.domain.services.audit_service import record_audit

engagement_branches_router = APIRouter(prefix="/engagements", tags=["engagements"])


@engagement_branches_router.get(
    "/{engagement_id}/branches",
    responses={200: {"model": Envelope[list[ExplorationBranchOut]]}},
)
async def list_exploration_branches(
    request: Request,
    engagement_id: uuid.UUID,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.WORKSPACE_READ)
    ),
) -> dict[str, Any]:
    del engagement_id
    rows = (
        (
            await ctx.session.execute(
                select(ExplorationBranch)
                .where(ExplorationBranch.engagement_id == ctx.engagement.id)
                .order_by(
                    ExplorationBranch.priority.asc(),
                    ExplorationBranch.created_at.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    checkpoint_rows = (
        await ctx.session.execute(
            select(CheckpointNode.branch_name, CheckpointNode.state_snapshot).where(
                CheckpointNode.engagement_id == ctx.engagement.id
            )
        )
    ).all()
    steps_map: dict[str, int] = {}
    for branch_name, snapshot in checkpoint_rows:
        raw = (snapshot or {}).get("step_count") if isinstance(snapshot, dict) else 0
        try:
            count = int(raw or 0)
        except (TypeError, ValueError):
            count = 0
        if count > steps_map.get(branch_name, 0):
            steps_map[branch_name] = count
    items = [
        ExplorationBranchOut.model_validate(row)
        .model_copy(update={"steps": steps_map.get(row.branch_name, 0)})
        .model_dump(mode="json")
        for row in rows
    ]
    return envelope(items, get_request_id(request))


@engagement_branches_router.post(
    "/{engagement_id}/branches/{branch_name}/skip",
    responses={200: {"model": Envelope[ExplorationBranchOut]}},
)
async def skip_exploration_branch(
    request: Request,
    engagement_id: uuid.UUID,
    branch_name: str,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    del engagement_id
    row = await ctx.session.scalar(
        select(ExplorationBranch).where(
            ExplorationBranch.engagement_id == ctx.engagement.id,
            ExplorationBranch.branch_name == branch_name,
        )
    )
    if row is None:
        raise NotFoundError("Exploration branch not found")
    if row.status is not ExplorationBranchStatus.PENDING:
        raise ConflictError("仅待探索分支支持跳过")
    row.status = ExplorationBranchStatus.CANCELLED
    row.summary = "用户已跳过该探索方向"
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.branch.skipped",
        resource_type="exploration_branch",
        resource_id=str(row.id),
        after={"branch_name": row.branch_name, "title": row.title, "status": row.status.value},
    )
    await ctx.session.commit()
    await ctx.session.refresh(row)
    item = ExplorationBranchOut.model_validate(row).model_dump(mode="json")
    return envelope(item, get_request_id(request))
