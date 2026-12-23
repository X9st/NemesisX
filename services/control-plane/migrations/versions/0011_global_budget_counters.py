"""Task-level global token/step counters for budget governance.

Revision ID: 0011_global_budget_counters
Revises: 0010_dynamic_scope_plan_revision
Create Date: 2026-12-23 10:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_global_budget_counters"
down_revision: str | None = "0010_dynamic_scope_plan_revision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "engagements",
        sa.Column(
            "steps_used",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "engagements",
        sa.Column(
            "budget_tokens_used",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.execute(
        "UPDATE engagements SET budget_tokens_used = "
        "COALESCE(NULLIF(token_usage->>'total_tokens', '')::bigint, 0)"
    )


def downgrade() -> None:
    op.drop_column("engagements", "budget_tokens_used")
    op.drop_column("engagements", "steps_used")
