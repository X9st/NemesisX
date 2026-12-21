"""Planner-dispatched exploration branches queue.

Revision ID: 0004_exploration_branches
Revises: 0003_builtin_tool_overrides
Create Date: 2026-12-21 12:40:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_exploration_branches"
down_revision: str | None = "0003_builtin_tool_overrides"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exploration_branches",
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("branch_name", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("objective", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "source",
            sa.Enum(
                "AUTO",
                "HUMAN",
                name="explorationbranchsource",
                native_enum=False,
                length=16,
            ),
            server_default=sa.text("'AUTO'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "RUNNING",
                "COMPLETED",
                "FAILED",
                "PAUSED",
                "CANCELLED",
                name="explorationbranchstatus",
                native_enum=False,
                length=16,
            ),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column("priority", sa.Integer(), server_default=sa.text("100"), nullable=False),
        sa.Column("root_checkpoint_id", sa.Uuid(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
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
            name=op.f("fk_exploration_branches_engagement_id_engagements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["root_checkpoint_id"],
            ["checkpoint_nodes.id"],
            name=op.f("fk_exploration_branches_root_checkpoint_id_checkpoint_nodes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exploration_branches")),
        sa.UniqueConstraint(
            "engagement_id",
            "branch_name",
            name="uq_exploration_branches_engagement_branch",
        ),
    )
    op.create_index(
        "ix_exploration_branches_engagement_id",
        "exploration_branches",
        ["engagement_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_exploration_branches_engagement_id", table_name="exploration_branches"
    )
    op.drop_table("exploration_branches")
