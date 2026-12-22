"""Structured engagement planning tables: goals and operating constraints."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import (
    ConstraintCategory,
    ConstraintEffect,
    GoalStatus,
)
from app.domain.models.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class EngagementGoal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One final assessment goal extracted from (or added to) a task."""

    __tablename__ = "engagement_goals"
    __table_args__ = (Index("ix_engagement_goals_engagement_id", "engagement_id"),)

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    vuln_class: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[GoalStatus] = mapped_column(
        enum_type(GoalStatus, 16),
        nullable=False,
        default=GoalStatus.PENDING,
        server_default=text("'PENDING'"),
    )
    evidence_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class EngagementConstraint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One ALLOW/DENY operating constraint, optionally disabled by the operator."""

    __tablename__ = "engagement_constraints"
    __table_args__ = (
        Index("ix_engagement_constraints_engagement_id", "engagement_id"),
    )

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    effect: Mapped[ConstraintEffect] = mapped_column(
        enum_type(ConstraintEffect, 16),
        nullable=False,
        default=ConstraintEffect.ALLOW,
        server_default=text("'ALLOW'"),
    )
    category: Mapped[ConstraintCategory] = mapped_column(
        enum_type(ConstraintCategory, 32),
        nullable=False,
        default=ConstraintCategory.GENERAL,
        server_default=text("'GENERAL'"),
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
