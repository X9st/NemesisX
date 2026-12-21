"""External extension tables: Skills, MCP servers and custom sandbox tools."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import McpServerStatus, McpTransport, SkillSourceType
from app.domain.models.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_type,
)


class Skill(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Workspace-scoped methodology skill (Markdown body + metadata)."""

    __tablename__ = "skills"
    __table_args__ = (Index("ix_skills_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    source_type: Mapped[SkillSourceType] = mapped_column(
        enum_type(SkillSourceType, 32),
        nullable=False,
        default=SkillSourceType.MANUAL,
        server_default=text("'MANUAL'"),
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class McpServer(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Workspace-scoped external MCP server with cached tool discovery."""

    __tablename__ = "mcp_servers"
    __table_args__ = (Index("ix_mcp_servers_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    transport: Mapped[McpTransport] = mapped_column(
        enum_type(McpTransport, 32),
        nullable=False,
        default=McpTransport.STREAMABLE_HTTP,
        server_default=text("'STREAMABLE_HTTP'"),
    )
    endpoint_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    secret_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("secret_vault.id", ondelete="SET NULL"), nullable=True
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    cached_tools: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[McpServerStatus] = mapped_column(
        enum_type(McpServerStatus, 16),
        nullable=False,
        default=McpServerStatus.UNKNOWN,
        server_default=text("'UNKNOWN'"),
    )


class CustomTool(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Workspace-scoped custom sandbox tool rendered from an argv template."""

    __tablename__ = "custom_tools"
    __table_args__ = (Index("ix_custom_tools_workspace_id", "workspace_id"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    parameters_schema: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    command_template: Mapped[str] = mapped_column(Text, nullable=False)
    requires_active_mode: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class BuiltinToolOverride(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-scoped overrides for built-in tools (enable flag + prompt hint)."""

    __tablename__ = "builtin_tool_overrides"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "tool_name",
            name="uq_builtin_tool_overrides_workspace_tool",
        ),
        Index("ix_builtin_tool_overrides_workspace_id", "workspace_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    custom_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
