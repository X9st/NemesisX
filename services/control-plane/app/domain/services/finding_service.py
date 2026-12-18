"""Atomic UPSERT helpers and finding lifecycle transitions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.domain.enums import AssetSource, AssetType, FindingStatus, Severity
from app.domain.models.asset import Asset
from app.domain.models.finding import Finding

ALLOWED_FINDING_TRANSITIONS: dict[FindingStatus, frozenset[FindingStatus]] = {
    FindingStatus.TRIAGING: frozenset(
        {FindingStatus.CONFIRMED, FindingStatus.FALSE_POSITIVE, FindingStatus.RISK_ACCEPTED}
    ),
    FindingStatus.CONFIRMED: frozenset(
        {FindingStatus.REMEDIATING, FindingStatus.FIXED, FindingStatus.FALSE_POSITIVE}
    ),
    FindingStatus.RISK_ACCEPTED: frozenset({FindingStatus.REOPENED, FindingStatus.REMEDIATING}),
    FindingStatus.REMEDIATING: frozenset({FindingStatus.FIXED, FindingStatus.REOPENED}),
    FindingStatus.FIXED: frozenset({FindingStatus.REOPENED}),
    FindingStatus.REOPENED: frozenset({FindingStatus.REMEDIATING, FindingStatus.FIXED}),
    FindingStatus.FALSE_POSITIVE: frozenset({FindingStatus.REOPENED}),
}


async def upsert_asset(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    asset_type: AssetType,
    identifier: str,
    normalized_host: str,
    source: AssetSource,
    tech_stack: list[str] | None = None,
    tags: list[str] | None = None,
    custom_attrs: dict[str, Any] | None = None,
    risk_score: float = 0.0,
    port: int | None = None,
) -> uuid.UUID:
    """INSERT ... ON CONFLICT (workspace_id, asset_type, identifier) DO UPDATE."""
    now = datetime.now(UTC)
    insert_stmt = pg_insert(Asset).values(
        workspace_id=workspace_id,
        asset_type=asset_type,
        identifier=identifier,
        normalized_host=normalized_host,
        port=port,
        tech_stack=list(tech_stack or []),
        tags=list(tags or []),
        custom_attrs=dict(custom_attrs or {}),
        source=source,
        risk_score=risk_score,
        last_seen_at=now,
    )
    stmt = insert_stmt.on_conflict_do_update(
        constraint="uq_assets_workspace_type_identifier",
        set_={
            "normalized_host": insert_stmt.excluded.normalized_host,
            "tech_stack": insert_stmt.excluded.tech_stack,
            "tags": insert_stmt.excluded.tags,
            "custom_attrs": insert_stmt.excluded.custom_attrs,
            "source": insert_stmt.excluded.source,
            "risk_score": insert_stmt.excluded.risk_score,
            "last_seen_at": insert_stmt.excluded.last_seen_at,
            "updated_at": func.now(),
            "deleted_at": None,
        },
    ).returning(Asset.id)
    result = await session.execute(stmt)
    asset_id: uuid.UUID = result.scalar_one()
    return asset_id


async def upsert_finding(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    engagement_id: uuid.UUID,
    asset_id: uuid.UUID,
    fingerprint: str,
    title: str,
    vuln_class: str,
    severity: Severity,
    cvss_score: float | None = None,
    status: FindingStatus = FindingStatus.TRIAGING,
    description_md: str | None = None,
    remediation_md: str | None = None,
    checkpoint_node_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Atomic dedupe by (workspace_id, fingerprint) for parallel branches."""
    insert_stmt = pg_insert(Finding).values(
        workspace_id=workspace_id,
        engagement_id=engagement_id,
        asset_id=asset_id,
        checkpoint_node_id=checkpoint_node_id,
        fingerprint=fingerprint,
        title=title,
        vuln_class=vuln_class,
        severity=severity,
        cvss_score=cvss_score,
        status=status,
        description_md=description_md,
        remediation_md=remediation_md,
    )
    stmt = insert_stmt.on_conflict_do_update(
        constraint="uq_findings_ws_fingerprint",
        set_={
            "title": insert_stmt.excluded.title,
            "severity": insert_stmt.excluded.severity,
            "cvss_score": insert_stmt.excluded.cvss_score,
            "description_md": insert_stmt.excluded.description_md,
            "remediation_md": insert_stmt.excluded.remediation_md,
            "checkpoint_node_id": insert_stmt.excluded.checkpoint_node_id,
            "updated_at": func.now(),
            "deleted_at": None,
        },
    ).returning(Finding.id)
    result = await session.execute(stmt)
    finding_id: uuid.UUID = result.scalar_one()
    if status is FindingStatus.CONFIRMED:
        await session.execute(
            update(Finding)
            .where(Finding.id == finding_id, Finding.status == FindingStatus.TRIAGING)
            .values(status=FindingStatus.CONFIRMED)
        )
    return finding_id


async def get_finding(session: AsyncSession, finding_id: uuid.UUID) -> Finding:
    finding = await session.scalar(
        select(Finding).where(Finding.id == finding_id, Finding.deleted_at.is_(None))
    )
    if finding is None:
        raise NotFoundError("Finding not found")
    return finding


async def transition_finding_status(
    session: AsyncSession, finding: Finding, new_status: FindingStatus
) -> Finding:
    """Apply the docs/02 finding state machine; same-status is a no-op."""
    if finding.status is new_status:
        return finding
    allowed = ALLOWED_FINDING_TRANSITIONS.get(finding.status, frozenset())
    if new_status not in allowed:
        raise ConflictError(
            f"Invalid finding status transition {finding.status.value} -> {new_status.value}"
        )
    finding.status = new_status
    await session.flush()
    return finding
