"""Milestone 7 workspace overrides for built-in tools.

Revision ID: 0003_builtin_tool_overrides
Revises: 0002_m6_extensions
Create Date: 2026-12-21 10:20:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_builtin_tool_overrides"
down_revision: str | None = "0002_m6_extensions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "builtin_tool_overrides",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("tool_name", sa.String(length=120), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("custom_prompt", sa.Text(), nullable=True),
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
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_builtin_tool_overrides_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_builtin_tool_overrides")),
        sa.UniqueConstraint(
            "workspace_id",
            "tool_name",
            name="uq_builtin_tool_overrides_workspace_tool",
        ),
    )
    op.create_index(
        "ix_builtin_tool_overrides_workspace_id",
        "builtin_tool_overrides",
        ["workspace_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_builtin_tool_overrides_workspace_id", table_name="builtin_tool_overrides"
    )
    op.drop_table("builtin_tool_overrides")
