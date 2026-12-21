"""Finding triage endpoints: CONFIRMED triggers Playbook compile + Memory distillation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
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
from app.core.errors import ForbiddenError, NotFoundError, UnprocessableError
from app.core.rbac import Permission, Role, has_permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import FindingStatus, Severity
from app.domain.models.asset import Asset
from app.domain.models.finding import Finding, Playbook
from app.domain.schemas import Envelope, FindingOut, FindingStatusUpdate, FindingUpdate
from app.domain.services.audit_service import record_audit
from app.domain.services.finding_report import build_finding_report_markdown
from app.domain.services.finding_service import (
    load_finding_evidence_counts,
    load_finding_evidence_requests,
    transition_finding_status,
)
from app.domain.services.workspace_service import resolve_workspace_role
from app.engine.memory import MemoryService
from app.events import EVENT_FINDING_CONFIRMED
from app.playbook.compiler import compile_and_verify_playbook

router = APIRouter(prefix="/findings", tags=["findings"])
workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/findings", tags=["findings"]
)


def _finding_out(
    finding: Finding,
    evidence_request: dict[str, Any] | None = None,
    evidence_count: int = 0,
) -> dict[str, Any]:
    payload = FindingOut.model_validate(finding).model_dump()
    payload["report_md"] = build_finding_report_markdown(
        finding, evidence_request=evidence_request
    )
    payload["evidence_request"] = evidence_request
    payload["evidence_count"] = evidence_count
    return FindingOut.model_validate(payload).model_dump(mode="json")


async def _load_finding_out(session: DbSession, finding: Finding) -> dict[str, Any]:
    requests = await load_finding_evidence_requests(session, [finding.id])
    counts = await load_finding_evidence_counts(session, [finding.id])
    return _finding_out(finding, requests.get(finding.id), counts.get(finding.id, 0))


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
    requests = await load_finding_evidence_requests(ctx.session, [row.id for row in rows])
    counts = await load_finding_evidence_counts(ctx.session, [row.id for row in rows])
    items = [
        _finding_out(row, requests.get(row.id), counts.get(row.id, 0)) for row in rows
    ]
    return envelope(items, get_request_id(request))


async def _load_finding_for_user(
    session: DbSession,
    current_user: CurrentUser,
    finding_id: uuid.UUID,
    permission: Permission,
) -> Finding:
    finding = await session.scalar(
        select(Finding).where(Finding.id == finding_id, Finding.deleted_at.is_(None))
    )
    if finding is None:
        raise NotFoundError("Finding not found")
    role = await resolve_workspace_role(session, current_user, finding.workspace_id)
    if role is None:
        raise NotFoundError("Finding not found")
    if not has_permission(role, permission):
        raise ForbiddenError(
            f"Role {role.value} is not allowed to perform '{permission.value}'"
        )
    return finding


def _finding_snapshot(finding: Finding) -> dict[str, Any]:
    return {
        "title": finding.title,
        "severity": finding.severity.value,
        "cvss_score": finding.cvss_score,
        "description_md": finding.description_md,
        "remediation_md": finding.remediation_md,
    }


@router.patch("/{finding_id}", responses={200: {"model": Envelope[FindingOut]}})
async def update_finding(
    finding_id: uuid.UUID,
    payload: FindingUpdate,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    finding = await _load_finding_for_user(
        session, current_user, finding_id, Permission.FINDING_TRIAGE_STATUS
    )
    changes = payload.model_dump(exclude_unset=True)
    before = _finding_snapshot(finding)
    if "title" in changes and changes["title"] is not None:
        title = str(changes["title"]).strip()
        if not title:
            raise UnprocessableError("漏洞标题不能为空")
        finding.title = title
    if "severity" in changes and changes["severity"] is not None:
        finding.severity = changes["severity"]
    if "cvss_score" in changes:
        finding.cvss_score = changes["cvss_score"]
    if "description_md" in changes:
        finding.description_md = changes["description_md"]
    if "remediation_md" in changes:
        finding.remediation_md = changes["remediation_md"]
    await session.flush()
    await session.refresh(finding)
    await record_audit(
        session,
        workspace_id=finding.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="finding.updated",
        resource_type="finding",
        resource_id=str(finding.id),
        before=before,
        after=_finding_snapshot(finding),
    )
    return envelope(
        await _load_finding_out(session, finding),
        get_request_id(request),
    )


@router.delete("/{finding_id}")
async def delete_finding(
    finding_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    finding = await _load_finding_for_user(
        session, current_user, finding_id, Permission.FINDING_TRIAGE_STATUS
    )
    now = datetime.now(UTC)
    playbooks = list(
        (
            await session.execute(
                select(Playbook).where(
                    Playbook.finding_id == finding.id,
                    Playbook.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    finding.deleted_at = now
    for playbook in playbooks:
        playbook.deleted_at = now
    await session.flush()
    await record_audit(
        session,
        workspace_id=finding.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="finding.deleted",
        resource_type="finding",
        resource_id=str(finding.id),
        before={
            "title": finding.title,
            "severity": finding.severity.value,
            "status": finding.status.value,
            "deleted_playbooks": len(playbooks),
        },
    )
    return envelope(
        {"id": str(finding.id), "deleted": True}, get_request_id(request)
    )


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
    role: Role | None = await resolve_workspace_role(
        session, current_user, finding.workspace_id
    )
    if role is None:
        raise NotFoundError("Finding not found")
    if not has_permission(role, Permission.FINDING_TRIAGE_STATUS):
        raise ForbiddenError(
            f"Role {role.value} is not allowed to perform 'finding:triage_status'"
        )

    old_status = finding.status
    if payload.status is old_status:
        return envelope(
            await _load_finding_out(session, finding),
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
        await _load_finding_out(session, finding),
        get_request_id(request),
    )
