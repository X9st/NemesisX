"""Structured engagement goals, constraints and initialized scope flag.

Revision ID: 0009_engagement_planning
Revises: 0008_wave_planning
Create Date: 2026-12-22 15:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_engagement_planning"
down_revision: str | None = "0008_wave_planning"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "engagements",
        sa.Column(
            "scope_rules_initialized",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_table(
        "engagement_goals",
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("vuln_class", sa.String(length=80), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "IN_PROGRESS",
                "ACHIEVED",
                "BLOCKED",
                name="goalstatus",
                native_enum=False,
                length=16,
            ),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column("evidence_summary", sa.Text(), nullable=True),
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
            name=op.f("fk_engagement_goals_engagement_id_engagements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_engagement_goals")),
    )
    op.create_index(
        "ix_engagement_goals_engagement_id",
        "engagement_goals",
        ["engagement_id"],
        unique=False,
    )
    op.create_table(
        "engagement_constraints",
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column(
            "effect",
            sa.Enum(
                "ALLOW",
                "DENY",
                name="constrainteffect",
                native_enum=False,
                length=16,
            ),
            server_default=sa.text("'ALLOW'"),
            nullable=False,
        ),
        sa.Column(
            "category",
            sa.Enum(
                "SCOPE",
                "VULN_RULE",
                "QUOTA",
                "AUTH",
                "GENERAL",
                name="constraintcategory",
                native_enum=False,
                length=32,
            ),
            server_default=sa.text("'GENERAL'"),
            nullable=False,
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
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
            name=op.f("fk_engagement_constraints_engagement_id_engagements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_engagement_constraints")),
    )
    op.create_index(
        "ix_engagement_constraints_engagement_id",
        "engagement_constraints",
        ["engagement_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_engagement_constraints_engagement_id",
        table_name="engagement_constraints",
    )
    op.drop_table("engagement_constraints")
    op.drop_index(
        "ix_engagement_goals_engagement_id",
        table_name="engagement_goals",
    )
    op.drop_table("engagement_goals")
    op.drop_column("engagements", "scope_rules_initialized")
