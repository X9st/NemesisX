"""Scope rule source marker and plan revision checkpoint support.

Revision ID: 0010_dynamic_scope_plan_revision
Revises: 0009_engagement_planning
Create Date: 2026-12-22 15:55:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_dynamic_scope_plan_revision"
down_revision: str | None = "0009_engagement_planning"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "scope_rules",
        sa.Column(
            "source",
            sa.Enum(
                "MANUAL",
                "DERIVED",
                "AUTO",
                name="scoperulesource",
                native_enum=False,
                length=16,
            ),
            server_default=sa.text("'MANUAL'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("scope_rules", "source")
