"""Engagement-scoped request fingerprints for cross-branch deduplication."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class EngagementRequestFingerprint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One normalized replay_http request already executed in this engagement."""

    __tablename__ = "engagement_request_fingerprints"
    __table_args__ = (
        UniqueConstraint(
            "engagement_id",
            "fingerprint",
            name="uq_engagement_request_fingerprints_engagement_fingerprint",
        ),
        Index("ix_engagement_request_fingerprints_engagement_id", "engagement_id"),
    )

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    request_key: Mapped[str] = mapped_column(Text, nullable=False)
    branch_name: Mapped[str] = mapped_column(String(120), nullable=False, default="main")
    method: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    url: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    checkpoint_node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("checkpoint_nodes.id", ondelete="SET NULL"), nullable=True
    )
    hint: Mapped[str | None] = mapped_column(Text, nullable=True)
