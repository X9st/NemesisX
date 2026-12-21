"""Milestone 6 schemas: skills, MCP servers and custom sandbox tools."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from app.domain.enums import McpServerStatus, McpTransport, SkillSourceType


class _ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------
class SkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    content: str = Field(min_length=1, max_length=200_000)
    tags: list[str] = Field(default_factory=list, max_length=50)
    is_enabled: bool = True


class SkillUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    content: str | None = Field(default=None, min_length=1, max_length=200_000)
    tags: list[str] | None = Field(default=None, max_length=50)
    is_enabled: bool | None = None

    @model_validator(mode="after")
    def _require_change(self) -> SkillUpdate:
        if all(
            value is None
            for value in (
                self.name,
                self.description,
                self.content,
                self.tags,
                self.is_enabled,
            )
        ):
            raise ValueError(
                "at least one of name, description, content, tags or is_enabled is required"
            )
        return self


class SkillOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    content: str
    tags: list[str]
    source_type: SkillSourceType
    is_enabled: bool
    call_count: int = 0
    last_used_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# MCP servers
# ---------------------------------------------------------------------------
class McpToolOut(BaseModel):
    """Cached MCP tool descriptor (JSON Schema preserved verbatim)."""

    model_config = ConfigDict(extra="allow")

    name: str
    description: str = ""
    inputSchema: dict[str, Any] = Field(default_factory=dict)
    annotations: dict[str, Any] = Field(default_factory=dict)


class McpServerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    transport: McpTransport = McpTransport.STREAMABLE_HTTP
    endpoint_url: str = Field(min_length=8, max_length=1024)
    secret_id: uuid.UUID | None = None
    # Convenience: inline Bearer token/API key encrypted into secret_vault.
    api_key: str | None = Field(
        default=None,
        max_length=8192,
        validation_alias=AliasChoices("api_key", "token", "bearer_token"),
    )
    is_enabled: bool = True


class McpServerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    transport: McpTransport | None = None
    endpoint_url: str | None = Field(default=None, min_length=8, max_length=1024)
    secret_id: uuid.UUID | None = None
    api_key: str | None = Field(
        default=None,
        max_length=8192,
        validation_alias=AliasChoices("api_key", "token", "bearer_token"),
    )
    is_enabled: bool | None = None

    @model_validator(mode="after")
    def _require_change(self) -> McpServerUpdate:
        if all(
            value is None
            for value in (
                self.name,
                self.description,
                self.transport,
                self.endpoint_url,
                self.api_key,
                self.is_enabled,
            )
        ) and "secret_id" not in self.model_fields_set:
            raise ValueError("at least one field must be provided")
        return self


class McpServerOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    transport: McpTransport
    endpoint_url: str
    secret_id: uuid.UUID | None
    is_enabled: bool
    cached_tools: list[McpToolOut]
    last_synced_at: datetime | None
    status: McpServerStatus
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Custom sandbox tools
# ---------------------------------------------------------------------------
class CustomToolCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    description: str = Field(default="", max_length=4000)
    parameters_schema: dict[str, Any] = Field(default_factory=dict)
    command_template: str = Field(min_length=1, max_length=8000)
    requires_active_mode: bool = True
    is_enabled: bool = True


class CustomToolUpdate(BaseModel):
    name: str | None = Field(
        default=None, min_length=1, max_length=120, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$"
    )
    description: str | None = Field(default=None, max_length=4000)
    parameters_schema: dict[str, Any] | None = None
    command_template: str | None = Field(default=None, min_length=1, max_length=8000)
    requires_active_mode: bool | None = None
    is_enabled: bool | None = None

    @model_validator(mode="after")
    def _require_change(self) -> CustomToolUpdate:
        if all(
            value is None
            for value in (
                self.name,
                self.description,
                self.parameters_schema,
                self.command_template,
                self.requires_active_mode,
                self.is_enabled,
            )
        ):
            raise ValueError("at least one field must be provided")
        return self


class CustomToolOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    parameters_schema: dict[str, Any]
    command_template: str
    requires_active_mode: bool
    is_enabled: bool
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Built-in tools
# ---------------------------------------------------------------------------
class BuiltinToolOut(BaseModel):
    name: str
    display_name: str
    description: str
    category: str
    bound_roles: list[str]
    requires_active_mode: bool
    parameters_schema: dict[str, Any]
    call_count: int
    is_enabled: bool
    custom_prompt: str | None
    is_core: bool


class BuiltinToolUpdate(BaseModel):
    is_enabled: bool | None = None
    custom_prompt: str | None = Field(default=None, max_length=2000)
    reset_to_default: bool = False

    @model_validator(mode="after")
    def _require_change(self) -> BuiltinToolUpdate:
        if self.reset_to_default:
            return self
        if self.is_enabled is None and "custom_prompt" not in self.model_fields_set:
            raise ValueError(
                "at least one of is_enabled, custom_prompt or reset_to_default is required"
            )
        return self
