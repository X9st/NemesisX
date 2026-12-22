"""Asset inventory and engagement scope rule tables."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import (
    AssetSource,
    AssetType,
    ScopeMatchType,
    ScopeRuleEffect,
    ScopeRuleSource,
)
from app.domain.models.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class Asset(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Tenant-scoped asset record queried through the Asset DSL."""

    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "asset_type",
            "identifier",
            name="uq_assets_workspace_type_identifier",
        ),
        Index("ix_assets_workspace_id", "workspace_id"),
        Index("ix_assets_tags_gin", "tags", postgresql_using="gin"),
        Index("ix_assets_tech_stack_gin", "tech_stack", postgresql_using="gin"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    asset_type: Mapped[AssetType] = mapped_column(
        enum_type(AssetType, 32), nullable=False
    )
    identifier: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tech_stack: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        nullable=False,
        default=list,
        server_default=text("'{}'::text[]"),
    )
    custom_attrs: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    source: Mapped[AssetSource] = mapped_column(
        enum_type(AssetSource, 32), nullable=False
    )
    external_ref_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    risk_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0")
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ScopeRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Allow/deny rule enforced by the SafetyGateway (DENY always wins)."""

    __tablename__ = "scope_rules"
    __table_args__ = (Index("ix_scope_rules_engagement_id", "engagement_id"),)

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    rule_effect: Mapped[ScopeRuleEffect] = mapped_column(
        enum_type(ScopeRuleEffect, 16), nullable=False
    )
    match_type: Mapped[ScopeMatchType] = mapped_column(
        enum_type(ScopeMatchType, 32), nullable=False
    )
    pattern: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    source: Mapped[ScopeRuleSource] = mapped_column(
        enum_type(ScopeRuleSource, 16),
        nullable=False,
        default=ScopeRuleSource.MANUAL,
        server_default=text("'MANUAL'"),
    )
