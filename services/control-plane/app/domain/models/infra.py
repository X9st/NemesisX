"""Execution nodes, LLM router pool and notification tables."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import (
    LlmHealthStatus,
    LlmInvocationRole,
    LlmInvocationStatus,
    LlmProvider,
    LlmTier,
    NotificationChannelType,
    RunnerStatus,
    Severity,
)
from app.domain.models.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class RunnerNode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Distributed nemesis-node runner (workspace_id NULL = shared global)."""

    __tablename__ = "runner_nodes"
    __table_args__ = (Index("ix_runner_nodes_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    labels: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[RunnerStatus] = mapped_column(
        enum_type(RunnerStatus, 16),
        nullable=False,
        default=RunnerStatus.OFFLINE,
        server_default=text("'OFFLINE'"),
    )
    cert_fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class RunnerBootstrapToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One-time short-lived bootstrap token (only its SHA-256 hash is stored)."""

    __tablename__ = "runner_bootstrap_tokens"
    __table_args__ = (Index("ix_runner_bootstrap_tokens_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    preset_labels: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class LlmEndpoint(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """LLM router pool entry (workspace_id NULL = global default pool)."""

    __tablename__ = "llm_endpoints"
    __table_args__ = (Index("ix_llm_endpoints_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    provider: Mapped[LlmProvider] = mapped_column(
        enum_type(LlmProvider, 32), nullable=False
    )
    tier: Mapped[LlmTier] = mapped_column(enum_type(LlmTier, 32), nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    secret_vault_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("secret_vault.id", ondelete="SET NULL"), nullable=True
    )
    weight: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )
    health_status: Mapped[LlmHealthStatus] = mapped_column(
        enum_type(LlmHealthStatus, 16),
        nullable=False,
        default=LlmHealthStatus.HEALTHY,
        server_default=text("'HEALTHY'"),
    )
    cooldown_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class LlmInvocationLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Immutable audit trail of every model invocation."""

    __tablename__ = "llm_invocation_logs"
    __table_args__ = (
        Index("ix_llm_invocation_logs_workspace_id", "workspace_id"),
        Index("ix_llm_invocation_logs_engagement_id", "engagement_id"),
        Index("ix_llm_invocation_logs_endpoint_id", "endpoint_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("engagements.id", ondelete="SET NULL"), nullable=True
    )
    endpoint_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[LlmInvocationRole] = mapped_column(
        enum_type(LlmInvocationRole, 32), nullable=False
    )
    prompt_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0"), server_default=text("0")
    )
    latency_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    status: Mapped[LlmInvocationStatus] = mapped_column(
        enum_type(LlmInvocationStatus, 32), nullable=False
    )
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    redacted_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class NotificationChannel(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Notification delivery channel configuration."""

    __tablename__ = "notification_channels"
    __table_args__ = (Index("ix_notification_channels_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    channel_type: Mapped[NotificationChannelType] = mapped_column(
        enum_type(NotificationChannelType, 32), nullable=False
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    secret_vault_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("secret_vault.id", ondelete="SET NULL"), nullable=True
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class NotificationRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Event subscription rule bound to a notification channel."""

    __tablename__ = "notification_rules"
    __table_args__ = (
        Index("ix_notification_rules_workspace_id", "workspace_id"),
        Index("ix_notification_rules_channel_id", "channel_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notification_channels.id", ondelete="CASCADE"), nullable=False
    )
    event_types: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    min_severity: Mapped[Severity | None] = mapped_column(
        enum_type(Severity, 16), nullable=True
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
