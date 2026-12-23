"""Engagement, DAG checkpoint and side-question tables."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import (
    CheckpointNodeType,
    EngagementStatus,
    OperationMode,
)
from app.domain.models.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


def _jsonb_object() -> Any:
    return mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )


class Engagement(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """A security assessment campaign bound to one workspace."""

    __tablename__ = "engagements"
    __table_args__ = (Index("ix_engagements_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[EngagementStatus] = mapped_column(
        enum_type(EngagementStatus, 32),
        nullable=False,
        default=EngagementStatus.DRAFT,
        server_default=text("'DRAFT'"),
    )
    operation_mode: Mapped[OperationMode] = mapped_column(
        enum_type(OperationMode, 32),
        nullable=False,
        default=OperationMode.READ_ONLY,
        server_default=text("'READ_ONLY'"),
    )
    runner_selector: Mapped[dict[str, Any]] = _jsonb_object()
    source_code_ref: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    safety_policy: Mapped[dict[str, Any]] = _jsonb_object()
    terminal_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Previous status preserved while the engagement is ARCHIVED (for unarchive).
    archived_from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # True once scope rules were derived from the description or managed via CRUD;
    # prevents policy sync from resurrecting explicitly deleted rules.
    scope_rules_initialized: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    token_usage: Mapped[dict[str, Any]] = _jsonb_object()
    # Task-level global counters shared by main and all concurrent workers.
    steps_used: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    budget_tokens_used: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    # Bound external extensions (resolved at creation; explicit lists).
    skill_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    mcp_server_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    custom_tool_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )


class CheckpointNode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Immutable DAG node enabling session time-travel (fork)."""

    __tablename__ = "checkpoint_nodes"
    __table_args__ = (
        Index("ix_checkpoint_nodes_engagement_id", "engagement_id"),
        Index("ix_checkpoint_nodes_parent_id", "parent_id"),
    )

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("checkpoint_nodes.id", ondelete="SET NULL"), nullable=True
    )
    branch_name: Mapped[str] = mapped_column(
        String(120), nullable=False, default="main", server_default=text("'main'")
    )
    node_type: Mapped[CheckpointNodeType] = mapped_column(
        enum_type(CheckpointNodeType, 32), nullable=False
    )
    state_snapshot: Mapped[dict[str, Any]] = _jsonb_object()
    payload: Mapped[dict[str, Any]] = _jsonb_object()
    # The FK constraint is created in the infra migration revision once
    # llm_invocation_logs exists (avoids a circular table dependency).
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "llm_invocation_logs.id",
            ondelete="SET NULL",
            name="fk_checkpoint_nodes_llm_call_id",
        ),
        nullable=True,
    )


class SideQuestion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Read-only side questions isolated from the main reasoning DAG."""

    __tablename__ = "side_questions"
    __table_args__ = (
        Index("ix_side_questions_engagement_id", "engagement_id"),
        Index("ix_side_questions_workspace_id", "workspace_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    checkpoint_node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("checkpoint_nodes.id", ondelete="SET NULL"), nullable=True
    )
    asked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    question_md: Mapped[str] = mapped_column(Text, nullable=False)
    answer_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_invocation_logs.id", ondelete="SET NULL"), nullable=True
    )


class EngagementAttachment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Operator-uploaded context file bound to an engagement command input."""

    __tablename__ = "engagement_attachments"
    __table_args__ = (
        Index("ix_engagement_attachments_engagement_id", "engagement_id"),
    )

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    text_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
