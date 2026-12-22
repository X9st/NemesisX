"""Engagement goals, operating constraints and task-level scope rule CRUD."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    get_engine,
    require_engagement_permission,
)
from app.core.envelope import envelope
from app.core.errors import NotFoundError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.enums import EngagementStatus, GoalStatus
from app.domain.models.planning import EngagementConstraint, EngagementGoal
from app.domain.schemas import (
    EngagementConstraintCreate,
    EngagementConstraintOut,
    EngagementConstraintUpdate,
    EngagementGoalCreate,
    EngagementGoalOut,
    EngagementGoalUpdate,
    Envelope,
)
from app.domain.services.audit_service import record_audit
from app.domain.services.planning_service import create_plan_revision
from app.engine.checkpoint_events import checkpoint_event_data
from app.events import EVENT_CHECKPOINT_CREATED, EVENT_ENGAGEMENT_STATUS

engagement_router = APIRouter(prefix="/engagements", tags=["engagements"])

_READ = Depends(require_engagement_permission(Permission.WORKSPACE_READ))
_WRITE = Depends(require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN))


class DeletedOut(BaseModel):
    id: uuid.UUID
    deleted: bool = True


async def _get_goal(
    ctx: EngagementContext, goal_id: uuid.UUID
) -> EngagementGoal:
    row = await ctx.session.scalar(
        select(EngagementGoal).where(
            EngagementGoal.id == goal_id,
            EngagementGoal.engagement_id == ctx.engagement.id,
        )
    )
    if row is None:
        raise NotFoundError("目标不存在")
    return row


async def _get_constraint(
    ctx: EngagementContext, constraint_id: uuid.UUID
) -> EngagementConstraint:
    row = await ctx.session.scalar(
        select(EngagementConstraint).where(
            EngagementConstraint.id == constraint_id,
            EngagementConstraint.engagement_id == ctx.engagement.id,
        )
    )
    if row is None:
        raise NotFoundError("操作约束不存在")
    return row


def _goal_payload(row: EngagementGoal) -> dict[str, Any]:
    return EngagementGoalOut.model_validate(row).model_dump(mode="json")


def _constraint_payload(row: EngagementConstraint) -> dict[str, Any]:
    return EngagementConstraintOut.model_validate(row).model_dump(mode="json")


async def _register_plan_revision(
    ctx: EngagementContext,
    request: Request,
    *,
    revision_type: str,
    resource: str,
    action: str,
    summary: str,
    detail: dict[str, Any],
    wake: bool,
) -> None:
    """Persist a PLAN_REVISION checkpoint and optionally wake Planner review."""
    node, payload = await create_plan_revision(
        ctx.session,
        engagement_id=ctx.engagement.id,
        revision={
            "revision_type": revision_type,
            "resource": resource,
            "action": action,
            "summary": summary,
            "detail": detail,
        },
        actor_user_id=ctx.user.id,
    )
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.plan_revision",
        resource_type="plan_revision",
        resource_id=str(node.id),
        after={"summary": summary, "revision_type": revision_type, "detail": detail},
    )
    engine = get_engine(request)
    wake_target = wake and ctx.engagement.status in {
        EngagementStatus.COMPLETED,
        EngagementStatus.PAUSED,
    }
    if wake_target:
        ctx.engagement.status = EngagementStatus.RUNNING
        ctx.engagement.terminal_reason = None
    await ctx.session.commit()
    await engine.events.publish(
        ctx.engagement.id,
        EVENT_CHECKPOINT_CREATED,
        checkpoint_event_data(node),
        workspace_id=ctx.engagement.workspace_id,
    )
    if wake_target:
        await engine.events.publish(
            ctx.engagement.id,
            EVENT_ENGAGEMENT_STATUS,
            {
                "status": ctx.engagement.status.value,
                "terminal_reason": ctx.engagement.terminal_reason,
                "branch": "main",
                "operation_mode": ctx.engagement.operation_mode.value,
            },
            workspace_id=ctx.engagement.workspace_id,
        )
        starter = getattr(engine, "start_wave_review", None)
        if callable(starter):
            starter(ctx.engagement.id)


# ---------------------------------------------------------------------------
# Goals
# ---------------------------------------------------------------------------
@engagement_router.get(
    "/{engagement_id}/goals",
    responses={200: {"model": Envelope[list[EngagementGoalOut]]}},
)
async def list_engagement_goals(
    engagement_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = _READ,
) -> dict[str, Any]:
    del engagement_id
    rows = (
        (
            await ctx.session.execute(
                select(EngagementGoal)
                .where(EngagementGoal.engagement_id == ctx.engagement.id)
                .order_by(EngagementGoal.created_at.asc(), EngagementGoal.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return envelope(
        [_goal_payload(row) for row in rows],
        get_request_id(request),
    )


@engagement_router.post(
    "/{engagement_id}/goals",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[EngagementGoalOut]}},
)
async def create_engagement_goal(
    engagement_id: uuid.UUID,
    payload: EngagementGoalCreate,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = EngagementGoal(
        engagement_id=ctx.engagement.id,
        title=payload.title,
        vuln_class=payload.vuln_class,
        status=payload.status,
        evidence_summary=payload.evidence_summary,
    )
    ctx.session.add(row)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.goal.created",
        resource_type="engagement_goal",
        resource_id=str(row.id),
        after=_goal_payload(row),
    )
    await _register_plan_revision(
        ctx,
        request,
        revision_type="goal.created",
        resource="goal",
        action="created",
        summary=f"新增目标：{row.title}",
        detail={"goal": _goal_payload(row)},
        wake=True,
    )
    return envelope(_goal_payload(row), get_request_id(request))


@engagement_router.patch(
    "/{engagement_id}/goals/{goal_id}",
    responses={200: {"model": Envelope[EngagementGoalOut]}},
)
async def update_engagement_goal(
    engagement_id: uuid.UUID,
    goal_id: uuid.UUID,
    payload: EngagementGoalUpdate,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = await _get_goal(ctx, goal_id)
    before = _goal_payload(row)
    changes = payload.model_dump(exclude_unset=True)
    for field in ("title", "vuln_class", "status", "evidence_summary"):
        if field in changes and (changes[field] is not None or field != "title"):
            if field == "status" and changes[field] is None:
                continue
            setattr(row, field, changes[field])
    await ctx.session.flush()
    await ctx.session.refresh(row)
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.goal.updated",
        resource_type="engagement_goal",
        resource_id=str(row.id),
        before=before,
        after=_goal_payload(row),
    )
    after = _goal_payload(row)
    core_changed = before["title"] != after["title"] or before["vuln_class"] != after["vuln_class"]
    active_status = after["status"] != before["status"] and after["status"] in {
        GoalStatus.PENDING.value,
        GoalStatus.IN_PROGRESS.value,
        GoalStatus.BLOCKED.value,
    }
    change_note = (
        f"{before['title']} → {after['title']}"
        if before["title"] != after["title"]
        else (
            f"状态 {before['status']} → {after['status']}"
            if before["status"] != after["status"]
            else "更新目标"
        )
    )
    await _register_plan_revision(
        ctx,
        request,
        revision_type="goal.updated",
        resource="goal",
        action="updated",
        summary=f"修改目标：{change_note}",
        detail={"before": before, "after": after},
        wake=core_changed or active_status,
    )
    return envelope(after, get_request_id(request))


@engagement_router.delete(
    "/{engagement_id}/goals/{goal_id}",
    responses={200: {"model": Envelope[DeletedOut]}},
)
async def delete_engagement_goal(
    engagement_id: uuid.UUID,
    goal_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = await _get_goal(ctx, goal_id)
    before = _goal_payload(row)
    await ctx.session.delete(row)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.goal.deleted",
        resource_type="engagement_goal",
        resource_id=str(row.id),
        before=before,
    )
    await _register_plan_revision(
        ctx,
        request,
        revision_type="goal.deleted",
        resource="goal",
        action="deleted",
        summary=f"删除目标：{before['title']}",
        detail={"goal": before},
        wake=False,
    )
    return envelope(
        DeletedOut(id=row.id).model_dump(mode="json"), get_request_id(request)
    )


# ---------------------------------------------------------------------------
# Constraints
# ---------------------------------------------------------------------------
@engagement_router.get(
    "/{engagement_id}/constraints",
    responses={200: {"model": Envelope[list[EngagementConstraintOut]]}},
)
async def list_engagement_constraints(
    engagement_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = _READ,
) -> dict[str, Any]:
    del engagement_id
    rows = (
        (
            await ctx.session.execute(
                select(EngagementConstraint)
                .where(EngagementConstraint.engagement_id == ctx.engagement.id)
                .order_by(
                    EngagementConstraint.created_at.asc(),
                    EngagementConstraint.id.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    return envelope(
        [_constraint_payload(row) for row in rows],
        get_request_id(request),
    )


@engagement_router.post(
    "/{engagement_id}/constraints",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[EngagementConstraintOut]}},
)
async def create_engagement_constraint(
    engagement_id: uuid.UUID,
    payload: EngagementConstraintCreate,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = EngagementConstraint(
        engagement_id=ctx.engagement.id,
        effect=payload.effect,
        category=payload.category,
        content=payload.content,
        enabled=payload.enabled,
    )
    ctx.session.add(row)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.constraint.created",
        resource_type="engagement_constraint",
        resource_id=str(row.id),
        after=_constraint_payload(row),
    )
    await _register_plan_revision(
        ctx,
        request,
        revision_type="constraint.created",
        resource="constraint",
        action="created",
        summary=f"新增约束：[{row.effect.value}][{row.category.value}] {row.content}",
        detail={"constraint": _constraint_payload(row)},
        wake=bool(row.enabled),
    )
    return envelope(_constraint_payload(row), get_request_id(request))


@engagement_router.patch(
    "/{engagement_id}/constraints/{constraint_id}",
    responses={200: {"model": Envelope[EngagementConstraintOut]}},
)
async def update_engagement_constraint(
    engagement_id: uuid.UUID,
    constraint_id: uuid.UUID,
    payload: EngagementConstraintUpdate,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = await _get_constraint(ctx, constraint_id)
    before = _constraint_payload(row)
    changes = payload.model_dump(exclude_unset=True)
    for field in ("effect", "category", "content", "enabled"):
        if field in changes and changes[field] is not None:
            setattr(row, field, changes[field])
    await ctx.session.flush()
    await ctx.session.refresh(row)
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.constraint.updated",
        resource_type="engagement_constraint",
        resource_id=str(row.id),
        before=before,
        after=_constraint_payload(row),
    )
    after = _constraint_payload(row)
    material = (
        before["effect"] != after["effect"]
        or before["category"] != after["category"]
        or before["content"] != after["content"]
        or (not before["enabled"] and after["enabled"])
    )
    label = "启用约束" if not before["enabled"] and after["enabled"] else "修改约束"
    await _register_plan_revision(
        ctx,
        request,
        revision_type="constraint.updated",
        resource="constraint",
        action="updated",
        summary=f"{label}：[{after['effect']}][{after['category']}] {after['content']}",
        detail={"before": before, "after": after},
        wake=bool(after["enabled"]) and material,
    )
    return envelope(after, get_request_id(request))


@engagement_router.delete(
    "/{engagement_id}/constraints/{constraint_id}",
    responses={200: {"model": Envelope[DeletedOut]}},
)
async def delete_engagement_constraint(
    engagement_id: uuid.UUID,
    constraint_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = await _get_constraint(ctx, constraint_id)
    before = _constraint_payload(row)
    await ctx.session.delete(row)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.constraint.deleted",
        resource_type="engagement_constraint",
        resource_id=str(row.id),
        before=before,
    )
    await _register_plan_revision(
        ctx,
        request,
        revision_type="constraint.deleted",
        resource="constraint",
        action="deleted",
        summary=f"删除约束：{before['content']}",
        detail={"constraint": before},
        wake=False,
    )
    return envelope(
        DeletedOut(id=row.id).model_dump(mode="json"), get_request_id(request)
    )
