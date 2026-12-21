"""Human command / intervention endpoint for the workbench command bar."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    get_engine,
    require_engagement_permission,
)
from app.core.envelope import envelope
from app.core.errors import ConflictError, UnprocessableError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.enums import EngagementStatus
from app.domain.models.engagement import CheckpointNode, EngagementAttachment
from app.domain.schemas import (
    CheckpointOut,
    EngagementInterventionRequest,
    Envelope,
)
from app.domain.services.audit_service import record_audit
from app.engine.checkpoint_events import checkpoint_event_data
from app.engine.exploration import cancel_pending_branches, register_human_branch
from app.engine.fork_service import (
    create_fork_checkpoint,
    create_inline_intervention_checkpoint,
)
from app.events import EVENT_CHECKPOINT_CREATED, EVENT_ENGAGEMENT_STATUS

engagement_router = APIRouter(prefix="/engagements", tags=["engagements"])

# COMPLETED engagements can be woken up by a new human instruction; only
# archived engagements are permanently closed.
_TERMINAL_STATUSES = frozenset({EngagementStatus.ARCHIVED})


async def _latest_checkpoint_on_branch(
    session: AsyncSession, engagement_id: uuid.UUID, branch: str | None
) -> CheckpointNode | None:
    stmt = select(CheckpointNode).where(CheckpointNode.engagement_id == engagement_id)
    if branch:
        stmt = stmt.where(CheckpointNode.branch_name == branch)
    row: CheckpointNode | None = await session.scalar(
        stmt.order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc()).limit(1)
    )
    return row


async def _resolve_attachments(
    session: AsyncSession, engagement_id: uuid.UUID, attachment_ids: list[uuid.UUID]
) -> list[EngagementAttachment]:
    """Load only attachments owned by this engagement (deduped, order kept)."""
    ordered = list(dict.fromkeys(attachment_ids))
    if not ordered:
        return []
    rows = (
        (
            await session.execute(
                select(EngagementAttachment).where(
                    EngagementAttachment.id.in_(ordered),
                    EngagementAttachment.engagement_id == engagement_id,
                )
            )
        )
        .scalars()
        .all()
    )
    by_id = {row.id: row for row in rows}
    missing = [str(attachment_id) for attachment_id in ordered if attachment_id not in by_id]
    if missing:
        raise UnprocessableError(
            "附件无效或不属于当前任务: " + ", ".join(missing)
        )
    return [by_id[attachment_id] for attachment_id in ordered]


@engagement_router.post(
    "/{engagement_id}/interventions",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[CheckpointOut]}},
)
async def submit_intervention(
    engagement_id: uuid.UUID,
    payload: EngagementInterventionRequest,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    """Inject a human command; start drafts or fork + continue active runs."""
    del engagement_id
    engagement = ctx.engagement
    instruction = payload.instruction.strip()
    if not instruction:
        raise UnprocessableError("指令内容不能为空")
    if engagement.status in _TERMINAL_STATUSES:
        raise ConflictError("任务已归档，无法发送指挥指令")
    attachments = await _resolve_attachments(
        ctx.session, engagement.id, payload.attachment_ids
    )

    engine = get_engine(request)
    previous_status = engagement.status
    starting = engagement.status is EngagementStatus.DRAFT
    requested_branch = (payload.branch_name or "").strip() or None
    status_changed = False
    if starting:
        node = await create_inline_intervention_checkpoint(
            ctx.session,
            engagement=engagement,
            instruction=instruction,
            branch_name="main",
            attachments=attachments,
        )
    else:
        parent = await _latest_checkpoint_on_branch(
            ctx.session, engagement.id, requested_branch
        )
        if parent is None and requested_branch:
            parent = await _latest_checkpoint_on_branch(ctx.session, engagement.id, None)
        if parent is None:
            node = await create_inline_intervention_checkpoint(
                ctx.session,
                engagement=engagement,
                instruction=instruction,
                branch_name=requested_branch or "main",
                attachments=attachments,
            )
        else:
            node = await create_fork_checkpoint(
                ctx.session,
                engagement=engagement,
                checkpoint_id=parent.id,
                branch_name=f"cmd-{uuid.uuid4().hex[:8]}",
                instruction_override=instruction,
                attachments=attachments,
            )

    stopped_statuses = {
        EngagementStatus.COMPLETED,
        EngagementStatus.CANCELLED,
        EngagementStatus.FAILED,
        EngagementStatus.PAUSED,
    }
    if previous_status in stopped_statuses:
        # Waking a stopped engagement must never resurrect stale queued branches.
        await cancel_pending_branches(
            ctx.session,
            engagement.id,
            reason="任务被人工指令唤醒，历史待执行分支已清理",
        )
    if not starting and node.branch_name != "main":
        await register_human_branch(
            ctx.session,
            engagement_id=engagement.id,
            branch_name=node.branch_name,
            instruction=instruction,
        )
    if engagement.status is not EngagementStatus.RUNNING:
        engagement.status = EngagementStatus.RUNNING
        engagement.terminal_reason = None
        status_changed = True
    await ctx.session.flush()
    await ctx.session.commit()

    await engine.events.publish(
        engagement.id,
        EVENT_CHECKPOINT_CREATED,
        checkpoint_event_data(node),
        workspace_id=engagement.workspace_id,
    )
    if status_changed:
        await engine.events.publish(
            engagement.id,
            EVENT_ENGAGEMENT_STATUS,
            {
                "status": engagement.status.value,
                "terminal_reason": engagement.terminal_reason,
                "branch": node.branch_name,
                "operation_mode": engagement.operation_mode.value,
            },
            workspace_id=engagement.workspace_id,
        )
    engine.start_branch(
        engagement.id,
        start_checkpoint_id=node.id,
        branch_name=node.branch_name,
        instruction_override=instruction,
    )
    await record_audit(
        ctx.session,
        workspace_id=engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.intervention.submitted",
        resource_type="engagement",
        resource_id=str(engagement.id),
        after={
            "checkpoint_id": str(node.id),
            "branch_name": node.branch_name,
            "started_from_draft": starting,
            "previous_status": previous_status.value,
            "instruction_chars": len(instruction),
            "attachment_ids": [str(item.id) for item in attachments],
            "attachment_count": len(attachments),
        },
    )
    await ctx.session.flush()
    return envelope(
        CheckpointOut.model_validate(node).model_dump(mode="json"),
        get_request_id(request),
    )
