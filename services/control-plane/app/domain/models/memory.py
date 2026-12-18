"""Cross-engagement experiential memory table (pgvector)."""

from __future__ import annotations

import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

EMBEDDING_DIMENSIONS = 1536

_COSINE_OPS: dict[str, str] = {"embedding": "vector_cosine_ops"}


class ExperienceMemory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured, desensitized bypass experience with a 1536-d vector."""

    __tablename__ = "experience_memories"
    __table_args__ = (
        Index("ix_experience_memories_workspace_id", "workspace_id"),
        Index(
            "ix_experience_memories_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops=_COSINE_OPS,
        ),
    )

    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    tech_fingerprints: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        nullable=False,
        default=list,
        server_default=text("'{}'::text[]"),
    )
    vuln_class: Mapped[str] = mapped_column(String(80), nullable=False)
    obstacle_summary: Mapped[str] = mapped_column(Text, nullable=False)
    bypass_strategy_md: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS), nullable=True
    )
    confidence_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.5, server_default=text("0.5")
    )
    usage_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
