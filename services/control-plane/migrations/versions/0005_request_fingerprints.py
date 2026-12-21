"""Engagement-level request fingerprints for cross-branch dedupe.

Revision ID: 0005_request_fingerprints
Revises: 0004_exploration_branches
Create Date: 2026-12-21 14:50:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_request_fingerprints"
down_revision: str | None = "0004_exploration_branches"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "engagement_request_fingerprints",
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("request_key", sa.Text(), nullable=False),
        sa.Column("branch_name", sa.String(length=120), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("checkpoint_node_id", sa.Uuid(), nullable=True),
        sa.Column("hint", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["engagement_id"],
            ["engagements.id"],
            name=op.f("fk_engagement_request_fingerprints_engagement_id_engagements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["checkpoint_node_id"],
            ["checkpoint_nodes.id"],
            name=op.f(
                "fk_engagement_request_fingerprints_checkpoint_node_id_checkpoint_nodes"
            ),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_engagement_request_fingerprints")),
        sa.UniqueConstraint(
            "engagement_id",
            "fingerprint",
            name="uq_engagement_request_fingerprints_engagement_fingerprint",
        ),
    )
    op.create_index(
        "ix_engagement_request_fingerprints_engagement_id",
        "engagement_request_fingerprints",
        ["engagement_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_engagement_request_fingerprints_engagement_id",
        table_name="engagement_request_fingerprints",
    )
    op.drop_table("engagement_request_fingerprints")
