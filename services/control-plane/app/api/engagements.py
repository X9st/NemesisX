"""Engagement lifecycle, checkpoint fork and side-question endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    get_engine,
    require_engagement_permission,
    require_permission,
)
from app.core.envelope import envelope
from app.core.errors import ConflictError, ForbiddenError
from app.core.rbac import Permission, has_permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import EngagementStatus
from app.domain.models.engagement import CheckpointNode, Engagement, SideQuestion
from app.domain.models.finding import Finding, Playbook
from app.domain.schemas import (
    CheckpointOut,
    EngagementControlRequest,
    EngagementCreate,
    EngagementOut,
    EngagementUpdate,
    Envelope,
    FindingCounts,
    ForkRequest,
    ForkResponse,
    SideQuestionOut,
    SideQuestionRequest,
)
from app.domain.services.audit_service import record_audit
from app.engine.fork_service import create_fork_checkpoint, create_side_question
from app.engine.orchestrator_lifecycle import checkpoint_event_data
from app.events import EVENT_CHECKPOINT_CREATED, EVENT_ENGAGEMENT_STATUS

workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/engagements", tags=["engagements"]
)
engagement_router = APIRouter(prefix="/engagements", tags=["engagements"])

_SEVERITY_BUCKETS = {"CRITICAL": "critical", "HIGH": "high", "MEDIUM": "medium", "LOW": "low"}
_EXECUTION_LOCKED_FIELDS = ("description", "runner_selector", "safety_policy")
_EXECUTION_LOCKED_MESSAGE = "任务已启动，执行配置已锁定，仅支持修改任务名称"


def _locked_execution_fields(
    engagement: Engagement, changes: dict[str, Any]
) -> list[str]:
    """Return execution fields the PATCH would change outside DRAFT status."""
    modified: list[str] = []
    for field in _EXECUTION_LOCKED_FIELDS:
        if field not in changes:
            continue
        incoming = changes[field]
        if field == "description":
            current: Any = engagement.description
        else:
            current = dict(getattr(engagement, field) or {})
            if incoming is None:
                # Existing PATCH semantics ignore null selector/policy values.
                continue
            incoming = dict(incoming)
        if incoming != current:
            modified.append(field)
    return modified


async def _finding_counts_map(
    session: AsyncSession, engagement_ids: list[uuid.UUID]
) -> dict[uuid.UUID, FindingCounts]:
    """Aggregate live finding counts per engagement in a single grouped query."""
    totals: dict[uuid.UUID, dict[str, int]] = {
        eid: {"critical": 0, "high": 0, "medium": 0, "low": 0} for eid in engagement_ids
    }
    if not engagement_ids:
        return {}
    rows = (
        await session.execute(
            select(Finding.engagement_id, Finding.severity, func.count())
            .where(
                Finding.engagement_id.in_(engagement_ids),
                Finding.deleted_at.is_(None),
            )
            .group_by(Finding.engagement_id, Finding.severity)
        )
    ).all()
    for engagement_id, severity, count in rows:
        bucket = _SEVERITY_BUCKETS.get(severity.value)
        if bucket is not None and engagement_id in totals:
            totals[engagement_id][bucket] = int(count)
    return {eid: FindingCounts(**values) for eid, values in totals.items()}


def _engagement_payload(
    engagement: Engagement, counts: FindingCounts | None = None
) -> dict[str, Any]:
    out = EngagementOut.model_validate(engagement)
    if counts is not None:
        out = out.model_copy(update={"finding_counts": counts})
    return out.model_dump(mode="json")


@workspace_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[EngagementOut]}},
)
async def create_engagement(
    payload: EngagementCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(
        require_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    engagement = Engagement(
        workspace_id=ctx.workspace_id,
        name=payload.name.strip(),
        description=payload.description,
        operation_mode=payload.operation_mode,
        runner_selector=dict(payload.runner_selector),
        safety_policy=dict(payload.safety_policy),
        source_code_ref=payload.source_code_ref,
        status=EngagementStatus.DRAFT,
        token_usage={},
    )
    ctx.session.add(engagement)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.created",
        resource_type="engagement",
        resource_id=str(engagement.id),
        after={
            "name": engagement.name,
            "operation_mode": engagement.operation_mode.value,
        },
    )
    return envelope(
        _engagement_payload(engagement, FindingCounts()),
        get_request_id(request),
    )


@workspace_router.get("", responses={200: {"model": Envelope[list[EngagementOut]]}})
async def list_engagements(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    del workspace_id
    rows = (
        await ctx.session.execute(
            select(Engagement)
            .where(
                Engagement.workspace_id == ctx.workspace_id,
                Engagement.deleted_at.is_(None),
            )
            .order_by(Engagement.created_at.desc(), Engagement.id.desc())
        )
    ).scalars().all()
    counts_map = await _finding_counts_map(ctx.session, [row.id for row in rows])
    items = [
        _engagement_payload(row, counts_map.get(row.id, FindingCounts()))
        for row in rows
    ]
    return envelope(items, get_request_id(request))


@engagement_router.get(
    "/{engagement_id}", responses={200: {"model": Envelope[EngagementOut]}}
)
async def get_engagement(
    request: Request,
    engagement_id: uuid.UUID,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.WORKSPACE_READ)
    ),
) -> dict[str, Any]:
    del engagement_id
    counts_map = await _finding_counts_map(ctx.session, [ctx.engagement.id])
    return envelope(
        _engagement_payload(
            ctx.engagement, counts_map.get(ctx.engagement.id, FindingCounts())
        ),
        get_request_id(request),
    )


@engagement_router.post(
    "/{engagement_id}/control",
    responses={200: {"model": Envelope[EngagementOut]}},
)
async def control_engagement(
    engagement_id: uuid.UUID,
    payload: EngagementControlRequest,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    del engagement_id
    engagement = ctx.engagement
    engine = get_engine(request)
    action = payload.action
    if action in {"start", "resume"}:
        if engagement.status in {EngagementStatus.COMPLETED, EngagementStatus.CANCELLED}:
            raise ConflictError(
                f"Cannot {action} an engagement in status {engagement.status.value}"
            )
        engagement.status = EngagementStatus.RUNNING
        engagement.terminal_reason = None
        await ctx.session.flush()
        engine.start_engagement(engagement.id)
    elif action == "pause":
        engagement.status = EngagementStatus.PAUSED
        engagement.terminal_reason = "USER_PAUSED"
        await engine.cancel_engagement(engagement.id)
        await ctx.session.flush()
    elif action == "cancel":
        engagement.status = EngagementStatus.CANCELLED
        engagement.terminal_reason = "USER_CANCELLED"
        await engine.cancel_engagement(engagement.id)
        await ctx.session.flush()
    await ctx.session.refresh(engagement)
    await engine.events.publish(
        engagement.id,
        EVENT_ENGAGEMENT_STATUS,
        {
            "status": engagement.status.value,
            "terminal_reason": engagement.terminal_reason,
            "branch": "main",
            "operation_mode": engagement.operation_mode.value,
        },
        workspace_id=engagement.workspace_id,
    )
    await record_audit(
        ctx.session,
        workspace_id=engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action=f"engagement.control.{action}",
        resource_type="engagement",
        resource_id=str(engagement.id),
        after={
            "status": engagement.status.value,
            "terminal_reason": engagement.terminal_reason,
        },
    )
    counts_map = await _finding_counts_map(ctx.session, [engagement.id])
    return envelope(
        _engagement_payload(engagement, counts_map.get(engagement.id, FindingCounts())),
        get_request_id(request),
    )


@engagement_router.patch(
    "/{engagement_id}", responses={200: {"model": Envelope[EngagementOut]}}
)
async def update_engagement(
    engagement_id: uuid.UUID,
    payload: EngagementUpdate,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    del engagement_id
    engagement = ctx.engagement
    changes = payload.model_dump(exclude_unset=True)
    if engagement.status != EngagementStatus.DRAFT:
        locked_fields = _locked_execution_fields(engagement, changes)
        if locked_fields:
            raise ConflictError(
                _EXECUTION_LOCKED_MESSAGE,
                extensions={"locked_fields": locked_fields},
            )
    before = {
        "name": engagement.name,
        "description": engagement.description,
        "operation_mode": engagement.operation_mode.value,
        "runner_selector": dict(engagement.runner_selector or {}),
        "safety_policy": dict(engagement.safety_policy or {}),
    }
    if "operation_mode" in changes and changes["operation_mode"] is not None:
        new_mode = changes["operation_mode"]
        if new_mode is not engagement.operation_mode:
            if not has_permission(ctx.role, Permission.ENGAGEMENT_SWITCH_ACTIVE_MODE):
                raise ForbiddenError(
                    f"Role {ctx.role.value} is not allowed to perform "
                    "'engagement:switch_active_mode'"
                )
            if engagement.status in {EngagementStatus.CANCELLED, EngagementStatus.ARCHIVED}:
                raise ConflictError(
                    f"Cannot change operation mode of an engagement in status "
                    f"{engagement.status.value}"
                )
            engagement.operation_mode = new_mode
    if "name" in changes and changes["name"] is not None:
        engagement.name = str(changes["name"]).strip()
    if "description" in changes:
        engagement.description = changes["description"]
    if "runner_selector" in changes and changes["runner_selector"] is not None:
        engagement.runner_selector = dict(changes["runner_selector"])
    if "safety_policy" in changes and changes["safety_policy"] is not None:
        engagement.safety_policy = dict(changes["safety_policy"])
    await ctx.session.flush()
    await ctx.session.refresh(engagement)
    engine = get_engine(request)
    await engine.events.publish(
        engagement.id,
        EVENT_ENGAGEMENT_STATUS,
        {
            "status": engagement.status.value,
            "terminal_reason": engagement.terminal_reason,
            "branch": "main",
            "operation_mode": engagement.operation_mode.value,
        },
        workspace_id=engagement.workspace_id,
    )
    await record_audit(
        ctx.session,
        workspace_id=engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.updated",
        resource_type="engagement",
        resource_id=str(engagement.id),
        before=before,
        after={
            "name": engagement.name,
            "description": engagement.description,
            "operation_mode": engagement.operation_mode.value,
            "runner_selector": dict(engagement.runner_selector or {}),
            "safety_policy": dict(engagement.safety_policy or {}),
        },
    )
    counts_map = await _finding_counts_map(ctx.session, [engagement.id])
    return envelope(
        _engagement_payload(engagement, counts_map.get(engagement.id, FindingCounts())),
        get_request_id(request),
    )


_ACTIVE_ENGAGEMENT_STATUSES = (
    EngagementStatus.QUEUED,
    EngagementStatus.RUNNING,
    EngagementStatus.PAUSED,
    EngagementStatus.DEGRADED,
)


@engagement_router.delete("/{engagement_id}")
async def delete_engagement(
    engagement_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    """Soft delete a non-running engagement and cascade-hide its findings."""
    del engagement_id
    engagement = ctx.engagement
    if engagement.status in _ACTIVE_ENGAGEMENT_STATUSES:
        raise ConflictError(
            "任务正在运行或处于活动状态，请先停止或取消任务后再删除"
        )
    now = datetime.now(UTC)
    findings = (
        (
            await ctx.session.execute(
                select(Finding).where(
                    Finding.engagement_id == engagement.id,
                    Finding.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    finding_ids = [row.id for row in findings]
    playbooks: list[Playbook] = []
    if finding_ids:
        playbooks = list(
            (
                await ctx.session.execute(
                    select(Playbook).where(
                        Playbook.finding_id.in_(finding_ids),
                        Playbook.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
    for finding_row in findings:
        finding_row.deleted_at = now
    for playbook_row in playbooks:
        playbook_row.deleted_at = now
    engagement.deleted_at = now
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.deleted",
        resource_type="engagement",
        resource_id=str(engagement.id),
        before={
            "name": engagement.name,
            "status": engagement.status.value,
            "operation_mode": engagement.operation_mode.value,
            "runner_selector": dict(engagement.runner_selector or {}),
            "safety_policy": dict(engagement.safety_policy or {}),
        },
        after={
            "deleted": True,
            "deleted_findings": len(findings),
            "deleted_playbooks": len(playbooks),
        },
    )
    return envelope(
        {"id": str(engagement.id), "deleted": True}, get_request_id(request)
    )


@engagement_router.get(
    "/{engagement_id}/checkpoints",
    responses={200: {"model": Envelope[list[CheckpointOut]]}},
)
async def list_checkpoints(
    request: Request,
    engagement_id: uuid.UUID,
    branch: str | None = Query(default=None),
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.WORKSPACE_READ)
    ),
) -> dict[str, Any]:
    del engagement_id
    stmt = select(CheckpointNode).where(
        CheckpointNode.engagement_id == ctx.engagement.id
    )
    if branch:
        stmt = stmt.where(CheckpointNode.branch_name == branch)
    rows = (
        await ctx.session.execute(
            stmt.order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
        )
    ).scalars().all()
    items = [CheckpointOut.model_validate(row).model_dump(mode="json") for row in rows]
    return envelope(items, get_request_id(request))


@engagement_router.post(
    "/{engagement_id}/checkpoints/{checkpoint_id}/fork",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[ForkResponse]}},
)
async def fork_checkpoint_endpoint(
    engagement_id: uuid.UUID,
    checkpoint_id: uuid.UUID,
    payload: ForkRequest,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_FORK_BRANCH)
    ),
) -> dict[str, Any]:
    del engagement_id
    node = await create_fork_checkpoint(
        ctx.session,
        engagement=ctx.engagement,
        checkpoint_id=checkpoint_id,
        branch_name=payload.branch_name,
        instruction_override=payload.instruction_override,
        injected_headers=payload.injected_headers,
    )
    engine = get_engine(request)
    await engine.events.publish(
        ctx.engagement.id,
        EVENT_CHECKPOINT_CREATED,
        checkpoint_event_data(node),
        workspace_id=ctx.engagement.workspace_id,
    )
    header_keys = sorted((payload.injected_headers or {}).keys())
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.branch.forked",
        resource_type="checkpoint_node",
        resource_id=str(node.id),
        after={
            "branch_name": node.branch_name,
            "parent_checkpoint_id": str(node.parent_id),
            "has_instruction_override": bool(payload.instruction_override),
            "injected_header_keys": header_keys,
        },
    )
    if ctx.engagement.status is EngagementStatus.RUNNING:
        engine.start_branch(
            ctx.engagement.id,
            start_checkpoint_id=node.id,
            branch_name=node.branch_name,
            instruction_override=payload.instruction_override,
        )
    response = ForkResponse(
        branch_name=node.branch_name,
        parent_checkpoint_id=node.parent_id or checkpoint_id,
        checkpoint=CheckpointOut.model_validate(node),
    )
    return envelope(response.model_dump(mode="json"), get_request_id(request))


@engagement_router.get(
    "/{engagement_id}/side-questions",
    responses={200: {"model": Envelope[list[SideQuestionOut]]}},
)
async def list_side_questions(
    engagement_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.WORKSPACE_READ)
    ),
) -> dict[str, Any]:
    del engagement_id
    rows = (
        (
            await ctx.session.execute(
                select(SideQuestion)
                .where(SideQuestion.engagement_id == ctx.engagement.id)
                .order_by(SideQuestion.created_at.asc(), SideQuestion.id.asc())
            )
        )
        .scalars()
        .all()
    )
    items = [SideQuestionOut.model_validate(row).model_dump(mode="json") for row in rows]
    return envelope(items, get_request_id(request))


@engagement_router.post(
    "/{engagement_id}/side-questions",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[SideQuestionOut]}},
)
async def create_side_question_endpoint(
    engagement_id: uuid.UUID,
    payload: SideQuestionRequest,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.WORKSPACE_READ)
    ),
) -> dict[str, Any]:
    del engagement_id
    engine = get_engine(request)
    row, _checkpoint = await create_side_question(
        ctx.session,
        engagement=ctx.engagement,
        question=payload.question,
        asked_by_user_id=ctx.user.id,
        side_role=engine.side_role(),
        checkpoint_id=payload.checkpoint_node_id,
    )
    return envelope(
        SideQuestionOut.model_validate(row).model_dump(mode="json"),
        get_request_id(request),
    )
