"""Workspace overview metrics aggregated for the dashboard."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, or_, select

from app.api.deps import get_engine, require_permission
from app.core.envelope import envelope
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import EngagementStatus, FindingStatus, Severity
from app.domain.models.asset import Asset
from app.domain.models.engagement import Engagement
from app.domain.models.finding import Finding, Playbook
from app.domain.models.infra import RunnerNode
from app.domain.schemas import (
    EngagementOut,
    Envelope,
    OverviewEngagementStats,
    OverviewFindingStats,
    OverviewOut,
    OverviewPlaybookStats,
    OverviewRunnerStats,
    OverviewTotal,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/overview", tags=["overview"])


@router.get("", responses={200: {"model": Envelope[OverviewOut]}})
async def workspace_overview(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    del workspace_id
    session = ctx.session
    ws = ctx.workspace_id

    engagement_counts: dict[str, int] = {
        row[0].value if hasattr(row[0], "value") else str(row[0]): int(row[1])
        for row in (
            await session.execute(
                select(Engagement.status, func.count())
                .where(
                    Engagement.workspace_id == ws,
                    Engagement.deleted_at.is_(None),
                )
                .group_by(Engagement.status)
            )
        ).all()
    }
    engagement_total = sum(engagement_counts.values())

    finding_status_counts: dict[str, int] = {
        row[0].value if hasattr(row[0], "value") else str(row[0]): int(row[1])
        for row in (
            await session.execute(
                select(Finding.status, func.count())
                .where(Finding.workspace_id == ws, Finding.deleted_at.is_(None))
                .group_by(Finding.status)
            )
        ).all()
    }
    finding_severity_counts: dict[str, int] = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): int(row[1])
        for row in (
            await session.execute(
                select(Finding.severity, func.count())
                .where(Finding.workspace_id == ws, Finding.deleted_at.is_(None))
                .group_by(Finding.severity)
            )
        ).all()
    }
    finding_total = sum(finding_status_counts.values())

    asset_total = int(
        await session.scalar(
            select(func.count())
            .select_from(Asset)
            .where(Asset.workspace_id == ws, Asset.deleted_at.is_(None))
        )
        or 0
    )
    playbook_total = int(
        await session.scalar(
            select(func.count())
            .select_from(Playbook)
            .where(Playbook.workspace_id == ws, Playbook.deleted_at.is_(None))
        )
        or 0
    )
    playbook_verified = int(
        await session.scalar(
            select(func.count())
            .select_from(Playbook)
            .where(
                Playbook.workspace_id == ws,
                Playbook.deleted_at.is_(None),
                Playbook.is_verified.is_(True),
            )
        )
        or 0
    )

    runner_rows = (
        (
            await session.execute(
                select(RunnerNode.id).where(
                    or_(
                        RunnerNode.workspace_id == ws,
                        RunnerNode.workspace_id.is_(None),
                    )
                )
            )
        )
        .scalars()
        .all()
    )
    hub = get_engine(request).hub
    online_runners = sum(1 for rid in runner_rows if hub is not None and hub.is_online(str(rid)))

    recent_rows = (
        (
            await session.execute(
                select(Engagement)
                .where(Engagement.workspace_id == ws, Engagement.deleted_at.is_(None))
                .order_by(Engagement.created_at.desc(), Engagement.id.desc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )

    overview = OverviewOut(
        engagements=OverviewEngagementStats(
            total=engagement_total,
            running=engagement_counts.get(EngagementStatus.RUNNING.value, 0),
            draft=engagement_counts.get(EngagementStatus.DRAFT.value, 0),
            completed=engagement_counts.get(EngagementStatus.COMPLETED.value, 0),
            paused=engagement_counts.get(EngagementStatus.PAUSED.value, 0),
            failed=engagement_counts.get(EngagementStatus.FAILED.value, 0),
            cancelled=engagement_counts.get(EngagementStatus.CANCELLED.value, 0),
        ),
        findings=OverviewFindingStats(
            total=finding_total,
            confirmed=finding_status_counts.get(FindingStatus.CONFIRMED.value, 0),
            triaging=finding_status_counts.get(FindingStatus.TRIAGING.value, 0),
            fixed=finding_status_counts.get(FindingStatus.FIXED.value, 0),
            by_severity={
                severity.value: finding_severity_counts.get(severity.value, 0)
                for severity in Severity
            },
        ),
        assets=OverviewTotal(total=asset_total),
        playbooks=OverviewPlaybookStats(total=playbook_total, verified=playbook_verified),
        runners=OverviewRunnerStats(total=len(runner_rows), online=online_runners),
        recent_engagements=[EngagementOut.model_validate(row) for row in recent_rows],
    )
    return envelope(overview.model_dump(mode="json"), get_request_id(request))
