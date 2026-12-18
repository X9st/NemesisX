"""Finding triage endpoints: CONFIRMED triggers Playbook compile + Memory distillation."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from app.api.deps import (
    CurrentUser,
    DbSession,
    get_client_ip,
    get_engine,
    require_permission,
)
from app.core.envelope import envelope
from app.core.errors import ForbiddenError, NotFoundError
from app.core.rbac import Permission, has_permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import FindingStatus, Severity
from app.domain.models.asset import Asset
from app.domain.models.finding import Finding
from app.domain.schemas import Envelope, FindingOut, FindingStatusUpdate
from app.domain.services.audit_service import record_audit
from app.domain.services.finding_service import transition_finding_status
from app.domain.services.workspace_service import resolve_workspace_role
from app.engine.memory import MemoryService
from app.events import EVENT_FINDING_CONFIRMED
from app.playbook.compiler import compile_and_verify_playbook

router = APIRouter(prefix="/findings", tags=["findings"])
workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/findings", tags=["findings"]
)


@workspace_router.get(
    "", responses={200: {"model": Envelope[list[FindingOut]]}}
)
async def list_workspace_findings(
    request: Request,
    workspace_id: uuid.UUID,
    engagement_id: uuid.UUID | None = Query(default=None),
    status_filter: FindingStatus | None = Query(default=None, alias="status"),
    severity: Severity | None = Query(default=None),
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    del workspace_id
    stmt = select(Finding).where(
        Finding.workspace_id == ctx.workspace_id,
        Finding.deleted_at.is_(None),
    )
    if engagement_id is not None:
        stmt = stmt.where(Finding.engagement_id == engagement_id)
    if status_filter is not None:
        stmt = stmt.where(Finding.status == status_filter)
    if severity is not None:
        stmt = stmt.where(Finding.severity == severity)
    rows = (
        (
            await ctx.session.execute(
                stmt.order_by(Finding.created_at.desc(), Finding.id.desc()).limit(500)
            )
        )
        .scalars()
        .all()
    )
    items = [FindingOut.model_validate(row).model_dump(mode="json") for row in rows]
    return envelope(items, get_request_id(request))


@router.patch(
    "/{finding_id}/status", responses={200: {"model": Envelope[FindingOut]}}
)
async def update_finding_status(
    finding_id: uuid.UUID,
    payload: FindingStatusUpdate,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    finding = await session.scalar(
        select(Finding).where(Finding.id == finding_id, Finding.deleted_at.is_(None))
    )
    if finding is None:
        raise NotFoundError("Finding not found")
    role = await resolve_workspace_role(session, current_user, finding.workspace_id)
    if role is None:
        raise NotFoundError("Finding not found")
    if not has_permission(role, Permission.FINDING_TRIAGE_STATUS):
        raise ForbiddenError(f"Role {role.value} is not allowed to perform 'finding:triage_status'")

    old_status = finding.status
    if payload.status is old_status:
        return envelope(
            FindingOut.model_validate(finding).model_dump(mode="json"),
            get_request_id(request),
        )
    await transition_finding_status(session, finding, payload.status)
    engine = get_engine(request)

    if payload.status is FindingStatus.CONFIRMED:
        asset = await session.get(Asset, finding.asset_id)
        tech_stack = list(asset.tech_stack or []) if asset is not None else []
        await MemoryService(session, engine.embedder).store_finding_memory(
            finding=finding,
            workspace_id=finding.workspace_id,
            tech_fingerprints=tech_stack,
        )
        await compile_and_verify_playbook(
            session,
            finding=finding,
            gateway=engine.gateway,
            triggered_by_user_id=current_user.id,
        )

    await session.refresh(finding)
    if payload.status is FindingStatus.CONFIRMED:
        await engine.events.publish(
            finding.engagement_id,
            EVENT_FINDING_CONFIRMED,
            {
                "finding_id": str(finding.id),
                "title": finding.title,
                "vuln_class": finding.vuln_class,
                "severity": finding.severity.value,
                "status": finding.status.value,
                "engagement_id": str(finding.engagement_id),
                "asset_id": str(finding.asset_id),
                "checkpoint_node_id": (
                    str(finding.checkpoint_node_id)
                    if finding.checkpoint_node_id is not None
                    else None
                ),
                "confirmed_by_user_id": str(current_user.id),
            },
            workspace_id=finding.workspace_id,
        )
    await record_audit(
        session,
        workspace_id=finding.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="finding.status.changed",
        resource_type="finding",
        resource_id=str(finding.id),
        before={"status": old_status.value},
        after={"status": finding.status.value},
    )
    return envelope(
        FindingOut.model_validate(finding).model_dump(mode="json"),
        get_request_id(request),
    )
