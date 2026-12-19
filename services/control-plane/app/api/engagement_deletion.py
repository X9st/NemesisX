"""Engagement deletion with optional, explicit related-data cleanup."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    require_engagement_permission,
)
from app.core.envelope import envelope
from app.core.errors import ConflictError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.enums import EngagementStatus
from app.domain.models.asset import Asset
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook
from app.domain.models.infra import LlmInvocationLog
from app.domain.schemas import EngagementDeleteOptions
from app.domain.services.audit_service import record_audit

engagement_router = APIRouter(prefix="/engagements", tags=["engagements"])

_ACTIVE_ENGAGEMENT_STATUSES = frozenset(
    {
        EngagementStatus.QUEUED,
        EngagementStatus.RUNNING,
        EngagementStatus.PAUSED,
        EngagementStatus.DEGRADED,
    }
)


async def _count(session: AsyncSession, stmt: Any) -> int:
    value = await session.scalar(stmt)
    return int(value or 0)


async def _related_asset_ids(
    session: AsyncSession,
    engagement: Engagement,
    finding_ids: list[uuid.UUID],
) -> list[uuid.UUID]:
    """Collect assets linked through findings or discovered endpoint snapshots."""
    asset_ids: set[uuid.UUID] = set()
    if finding_ids:
        rows = (
            await session.execute(
                select(Finding.asset_id).where(Finding.id.in_(finding_ids)).distinct()
            )
        ).scalars().all()
        asset_ids.update(rows)
    checkpoints = (
        await session.execute(
            select(CheckpointNode.state_snapshot).where(
                CheckpointNode.engagement_id == engagement.id
            )
        )
    ).scalars().all()
    for snapshot in checkpoints:
        if not isinstance(snapshot, dict):
            continue
        discovered = snapshot.get("discovered_endpoint_ids")
        if not isinstance(discovered, list):
            continue
        for raw in discovered:
            if isinstance(raw, str):
                try:
                    asset_ids.add(uuid.UUID(raw))
                except ValueError:
                    continue
    if not asset_ids:
        return []
    existing = (
        await session.execute(
            select(Asset.id).where(
                Asset.workspace_id == engagement.workspace_id,
                Asset.id.in_(asset_ids),
                Asset.deleted_at.is_(None),
            )
        )
    ).scalars().all()
    return list(existing)


async def _delete_related_data(
    session: AsyncSession,
    engagement: Engagement,
    options: EngagementDeleteOptions,
    now: datetime,
) -> dict[str, Any]:
    finding_ids = list(
        (
            await session.execute(
                select(Finding.id).where(Finding.engagement_id == engagement.id)
            )
        ).scalars().all()
    )
    deleted_findings = 0
    deleted_playbooks = 0
    deleted_assets = 0
    shared_assets_retained = 0
    deleted_evidence = 0
    deleted_llm_logs = 0

    if options.delete_findings:
        deleted_findings = await _count(
            session,
            select(func.count())
            .select_from(Finding)
            .where(
                Finding.engagement_id == engagement.id,
                Finding.deleted_at.is_(None),
            ),
        )
        await session.execute(
            update(Finding)
            .where(
                Finding.engagement_id == engagement.id,
                Finding.deleted_at.is_(None),
            )
            .values(deleted_at=now)
        )

    if options.delete_playbooks and finding_ids:
        deleted_playbooks = await _count(
            session,
            select(func.count())
            .select_from(Playbook)
            .where(
                Playbook.finding_id.in_(finding_ids),
                Playbook.deleted_at.is_(None),
            ),
        )
        await session.execute(
            update(Playbook)
            .where(
                Playbook.finding_id.in_(finding_ids),
                Playbook.deleted_at.is_(None),
            )
            .values(deleted_at=now)
        )

    if options.delete_assets:
        for asset_id in await _related_asset_ids(session, engagement, finding_ids):
            shared = await session.scalar(
                select(Finding.id)
                .where(
                    Finding.workspace_id == engagement.workspace_id,
                    Finding.asset_id == asset_id,
                    Finding.engagement_id != engagement.id,
                    Finding.deleted_at.is_(None),
                )
                .limit(1)
            )
            if shared is not None:
                shared_assets_retained += 1
                continue
            asset = await session.get(Asset, asset_id)
            if asset is None or asset.deleted_at is not None:
                continue
            asset.deleted_at = now
            deleted_assets += 1

    if options.delete_evidence and finding_ids:
        deleted_evidence = await _count(
            session,
            select(func.count())
            .select_from(EvidenceCapsule)
            .where(EvidenceCapsule.finding_id.in_(finding_ids)),
        )
        await session.execute(
            delete(EvidenceCapsule).where(EvidenceCapsule.finding_id.in_(finding_ids))
        )

    if options.delete_llm_logs:
        deleted_llm_logs = await _count(
            session,
            select(func.count())
            .select_from(LlmInvocationLog)
            .where(LlmInvocationLog.engagement_id == engagement.id),
        )
        await session.execute(
            delete(LlmInvocationLog).where(
                LlmInvocationLog.engagement_id == engagement.id
            )
        )

    return {
        "deleted_findings": deleted_findings,
        "deleted_playbooks": deleted_playbooks,
        "deleted_assets": deleted_assets,
        "shared_assets_retained": shared_assets_retained,
        "deleted_evidence": deleted_evidence,
        "deleted_llm_logs": deleted_llm_logs,
    }


@engagement_router.delete("/{engagement_id}")
async def delete_engagement(
    engagement_id: uuid.UUID,
    request: Request,
    payload: EngagementDeleteOptions | None = Body(default=None),
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    """Soft delete a non-running engagement and optionally clean related data."""
    del engagement_id
    engagement = ctx.engagement
    if engagement.status in _ACTIVE_ENGAGEMENT_STATUSES:
        raise ConflictError(
            "任务正在运行或处于活动状态，请先停止或取消任务后再删除"
        )
    options = payload or EngagementDeleteOptions()
    now = datetime.now(UTC)
    counts = await _delete_related_data(ctx.session, engagement, options, now)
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
            **options.model_dump(),
            **counts,
        },
    )
    return envelope(
        {"id": str(engagement.id), "deleted": True}, get_request_id(request)
    )
