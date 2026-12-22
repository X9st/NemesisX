"""Add wave number to exploration branches for multi-wave planning.

Revision ID: 0008_wave_planning
Revises: 0007_engagement_attachments
Create Date: 2026-12-22 09:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_wave_planning"
down_revision: str | None = "0007_engagement_attachments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "exploration_branches",
        sa.Column(
            "wave",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )


def downgrade() -> None:
    op.drop_column("exploration_branches", "wave")
