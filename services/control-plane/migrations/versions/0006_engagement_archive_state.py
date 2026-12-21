"""Preserve previous engagement status for archive/unarchive.

Revision ID: 0006_engagement_archive_state
Revises: 0005_request_fingerprints
Create Date: 2026-12-21 17:15:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_engagement_archive_state"
down_revision: str | None = "0005_request_fingerprints"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "engagements",
        sa.Column("archived_from_status", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("engagements", "archived_from_status")
