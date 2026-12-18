"""Findings, evidence capsules, deterministic playbooks and retest runs."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import (
    EvidenceCapsuleType,
    FindingStatus,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    Severity,
)
from app.domain.models.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class Finding(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Deduplicated vulnerability finding inside a workspace."""

    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint("workspace_id", "fingerprint", name="uq_findings_ws_fingerprint"),
        Index("ix_findings_workspace_id", "workspace_id"),
        Index("ix_findings_engagement_id", "engagement_id"),
        Index("ix_findings_asset_id", "asset_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False
    )
    checkpoint_node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("checkpoint_nodes.id", ondelete="SET NULL"), nullable=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    vuln_class: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[Severity] = mapped_column(enum_type(Severity, 16), nullable=False)
    cvss_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[FindingStatus] = mapped_column(
        enum_type(FindingStatus, 32),
        nullable=False,
        default=FindingStatus.TRIAGING,
        server_default=text("'TRIAGING'"),
    )
    description_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    remediation_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    code_location: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )


class EvidenceCapsule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Immutable evidence archive stored in S3/MinIO."""

    __tablename__ = "evidence_capsules"
    __table_args__ = (Index("ix_evidence_capsules_finding_id", "finding_id"),)

    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False
    )
    capsule_type: Mapped[EvidenceCapsuleType] = mapped_column(
        enum_type(EvidenceCapsuleType, 32), nullable=False
    )
    s3_object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )


class Playbook(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """0-Token deterministic verification script compiled from a finding."""

    __tablename__ = "playbooks"
    __table_args__ = (
        Index("ix_playbooks_workspace_id", "workspace_id"),
        Index("ix_playbooks_finding_id", "finding_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    format: Mapped[PlaybookFormat] = mapped_column(
        enum_type(PlaybookFormat, 32), nullable=False
    )
    script_content: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    is_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    last_run_status: Mapped[RetestResult | None] = mapped_column(
        enum_type(RetestResult, 32), nullable=True
    )


class RetestRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single deterministic or AI-adaptive retest attempt."""

    __tablename__ = "retest_runs"
    __table_args__ = (
        Index("ix_retest_runs_finding_id", "finding_id"),
        Index("ix_retest_runs_playbook_id", "playbook_id"),
    )

    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False
    )
    playbook_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("playbooks.id", ondelete="SET NULL"), nullable=True
    )
    execution_mode: Mapped[RetestExecutionMode] = mapped_column(
        enum_type(RetestExecutionMode, 32), nullable=False
    )
    result: Mapped[RetestResult] = mapped_column(
        enum_type(RetestResult, 32), nullable=False
    )
    token_cost: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    evidence_capsule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("evidence_capsules.id", ondelete="SET NULL"), nullable=True
    )
    triggered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
