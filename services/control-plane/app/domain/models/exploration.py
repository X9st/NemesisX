"""Exploration branches auto-dispatched by the planner or created by humans."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import ExplorationBranchSource, ExplorationBranchStatus
from app.domain.models.base import (
    Base,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)

if TYPE_CHECKING:  # pragma: no cover
    pass


class ExplorationBranch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One tracked exploration direction (auto-planned or human instructed)."""

    __tablename__ = "exploration_branches"
    __table_args__ = (
        Index("ix_exploration_branches_engagement_id", "engagement_id"),
        UniqueConstraint(
            "engagement_id",
            "branch_name",
            name="uq_exploration_branches_engagement_branch",
        ),
    )

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    branch_name: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    objective: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    source: Mapped[ExplorationBranchSource] = mapped_column(
        enum_type(ExplorationBranchSource, 16),
        nullable=False,
        default=ExplorationBranchSource.AUTO,
        server_default=text("'AUTO'"),
    )
    status: Mapped[ExplorationBranchStatus] = mapped_column(
        enum_type(ExplorationBranchStatus, 16),
        nullable=False,
        default=ExplorationBranchStatus.PENDING,
        server_default=text("'PENDING'"),
    )
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )
    # Planner wave that dispatched this branch (1 = initial planning round).
    wave: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    root_checkpoint_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("checkpoint_nodes.id", ondelete="SET NULL"), nullable=True
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
