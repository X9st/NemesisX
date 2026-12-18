"""Pydantic v2 request/response schemas for the v1 API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.domain.enums import (
    AssetSource,
    AssetType,
    SecretType,
    WorkspaceRole,
)


class _ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(_ORMModel):
    id: uuid.UUID
    email: str
    display_name: str
    is_system_admin: bool
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


# ---------------------------------------------------------------------------
# Workspaces & members
# ---------------------------------------------------------------------------
class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    quota_config: dict[str, Any] = Field(default_factory=dict)


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    quota_config: dict[str, Any] | None = None


class WorkspaceOut(_ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    quota_config: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    role: str | None = None


class MemberAdd(BaseModel):
    email: EmailStr
    role: WorkspaceRole

    @field_validator("role")
    @classmethod
    def _reject_system_admin(cls, value: WorkspaceRole) -> WorkspaceRole:
        if value is WorkspaceRole.SYSTEM_ADMIN:
            raise ValueError("SYSTEM_ADMIN cannot be assigned as a workspace role")
        return value


class MemberUpdate(BaseModel):
    role: WorkspaceRole

    @field_validator("role")
    @classmethod
    def _reject_system_admin(cls, value: WorkspaceRole) -> WorkspaceRole:
        if value is WorkspaceRole.SYSTEM_ADMIN:
            raise ValueError("SYSTEM_ADMIN cannot be assigned as a workspace role")
        return value


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    role: WorkspaceRole
    created_at: datetime


# ---------------------------------------------------------------------------
# Secret vault
# ---------------------------------------------------------------------------
class SecretCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    secret_type: SecretType
    payload: dict[str, Any] = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SecretOut(BaseModel):
    id: uuid.UUID
    name: str
    secret_type: SecretType
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class SecretRevealOut(BaseModel):
    id: uuid.UUID
    name: str
    secret_type: SecretType
    payload: dict[str, Any]


# ---------------------------------------------------------------------------
# Assets
# ---------------------------------------------------------------------------
class AssetCreate(BaseModel):
    asset_type: AssetType
    identifier: str = Field(min_length=1, max_length=2048)
    normalized_host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=0, le=65535)
    tech_stack: list[str] = Field(default_factory=list, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=100)
    custom_attrs: dict[str, Any] = Field(default_factory=dict)
    source: AssetSource = AssetSource.MANUAL
    external_ref_id: str | None = Field(default=None, max_length=255)
    risk_score: float = Field(default=0.0, ge=0.0, le=10.0)
    last_seen_at: datetime | None = None


class AssetOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    asset_type: AssetType
    identifier: str
    normalized_host: str
    port: int | None
    tech_stack: list[str]
    tags: list[str]
    custom_attrs: dict[str, Any]
    source: AssetSource
    external_ref_id: str | None
    risk_score: float
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AssetQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4096)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class AssetAggregates(BaseModel):
    total: int
    by_type: dict[str, int]
    by_source: dict[str, int]
    max_risk: float | None
    avg_risk: float | None


class AssetQueryData(BaseModel):
    items: list[AssetOut]
    aggregates: AssetAggregates


# ---------------------------------------------------------------------------
# Audit logs
# ---------------------------------------------------------------------------
class AuditLogOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID | None
    actor_user_id: uuid.UUID | None
    actor_ip: str | None
    action: str
    resource_type: str
    resource_id: str | None
    before_snapshot: dict[str, Any] | None
    after_snapshot: dict[str, Any] | None
    created_at: datetime
