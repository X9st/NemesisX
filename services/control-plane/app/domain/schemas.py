"""Pydantic v2 request/response schemas for the v1 API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.domain.enums import (
    AssetSource,
    AssetType,
    CheckpointNodeType,
    EngagementStatus,
    FindingStatus,
    LlmHealthStatus,
    LlmProvider,
    LlmTier,
    NotificationChannelType,
    OperationMode,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    RunnerStatus,
    SecretType,
    Severity,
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


# ---------------------------------------------------------------------------
# Engagements, checkpoints, side questions & findings (Milestone 3)
# ---------------------------------------------------------------------------
class EngagementCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    operation_mode: OperationMode = OperationMode.READ_ONLY
    runner_selector: dict[str, str] = Field(default_factory=dict)
    safety_policy: dict[str, Any] = Field(default_factory=dict)
    source_code_ref: dict[str, Any] | None = None


class EngagementOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str | None
    status: EngagementStatus
    operation_mode: OperationMode
    runner_selector: dict[str, Any]
    source_code_ref: dict[str, Any] | None
    safety_policy: dict[str, Any]
    terminal_reason: str | None
    token_usage: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class EngagementControlRequest(BaseModel):
    action: Literal["start", "pause", "resume", "cancel"]


class CheckpointOut(_ORMModel):
    id: uuid.UUID
    engagement_id: uuid.UUID
    parent_id: uuid.UUID | None
    branch_name: str
    node_type: CheckpointNodeType
    state_snapshot: dict[str, Any]
    payload: dict[str, Any]
    created_at: datetime


class ForkRequest(BaseModel):
    branch_name: str | None = Field(default=None, min_length=1, max_length=120)
    instruction_override: str | None = Field(default=None, max_length=2000)
    injected_headers: dict[str, str] | None = None


class ForkResponse(BaseModel):
    branch_name: str
    parent_checkpoint_id: uuid.UUID
    checkpoint: CheckpointOut


class SideQuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    checkpoint_node_id: uuid.UUID | None = None


class SideQuestionOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    engagement_id: uuid.UUID
    checkpoint_node_id: uuid.UUID | None
    asked_by_user_id: uuid.UUID | None
    question_md: str
    answer_md: str | None
    llm_call_id: uuid.UUID | None
    created_at: datetime


class FindingStatusUpdate(BaseModel):
    status: FindingStatus


class FindingOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    engagement_id: uuid.UUID
    asset_id: uuid.UUID
    checkpoint_node_id: uuid.UUID | None
    fingerprint: str
    title: str
    vuln_class: str
    severity: Severity
    cvss_score: float | None
    status: FindingStatus
    description_md: str | None
    remediation_md: str | None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Milestone 4: envelopes, replay, retests, playbooks, runners, settings
# ---------------------------------------------------------------------------
class ResponseMeta(BaseModel):
    """Envelope metadata; extra keys (e.g. pagination) are preserved."""

    model_config = ConfigDict(extra="allow")

    request_id: str
    pagination: dict[str, Any] | None = None


class Envelope[T](BaseModel):
    """Uniform API response envelope used for OpenAPI response schemas."""

    data: T
    meta: ResponseMeta


class EngagementUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    operation_mode: OperationMode | None = None


class ReplayRequest(BaseModel):
    method: str = Field(default="GET", min_length=1, max_length=16)
    url: str = Field(min_length=1, max_length=4096)
    headers: dict[str, str] = Field(default_factory=dict)
    body: str | None = Field(default=None, max_length=1_048_576)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=120.0)
    checkpoint_node_id: uuid.UUID | None = None


class ReplayResult(BaseModel):
    status_code: int
    headers: dict[str, str] = Field(default_factory=dict)
    body: str = ""
    blocked: bool = False
    block_reason: str = ""
    duration_ms: int = 0
    evidence_sha256: str | None = None
    url: str = ""
    method: str = "GET"


class RetestRequest(BaseModel):
    mode: Literal["auto", "deterministic", "ai"] = "auto"
    timeout_seconds: float = Field(default=60.0, ge=1.0, le=300.0)


class RetestOut(_ORMModel):
    id: uuid.UUID
    finding_id: uuid.UUID
    playbook_id: uuid.UUID | None
    execution_mode: RetestExecutionMode
    result: RetestResult
    token_cost: int
    evidence_capsule_id: uuid.UUID | None
    triggered_by_user_id: uuid.UUID | None
    created_at: datetime
    reason: str = ""
    replay: ReplayResult | None = None


class PlaybookOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    finding_id: uuid.UUID
    format: PlaybookFormat
    script_content: str
    version: int
    is_verified: bool
    last_run_status: RetestResult | None
    created_at: datetime
    updated_at: datetime


class PlaybookUpdateRequest(BaseModel):
    script_content: str = Field(min_length=1, max_length=200_000)


class RunnerOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID | None
    name: str
    labels: dict[str, Any]
    status: RunnerStatus
    online: bool
    metrics: dict[str, Any]
    last_heartbeat_at: datetime | None
    created_at: datetime


class RunnerTokenRequest(BaseModel):
    ttl_minutes: int = Field(default=30, ge=1, le=1440)
    preset_labels: dict[str, str] = Field(default_factory=dict)


class RunnerTokenOut(BaseModel):
    token: str
    expires_at: datetime


class LlmEndpointOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID | None
    name: str
    provider: LlmProvider
    tier: LlmTier
    base_url: str
    model_name: str
    secret_vault_id: uuid.UUID | None
    weight: int
    health_status: LlmHealthStatus
    cooldown_until: datetime | None
    created_at: datetime


class LlmEndpointCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    provider: LlmProvider
    tier: LlmTier
    base_url: str = Field(min_length=1, max_length=512)
    model_name: str = Field(min_length=1, max_length=160)
    secret_vault_id: uuid.UUID | None = None
    weight: int = Field(default=100, ge=0, le=1000)


class LlmEndpointUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    provider: LlmProvider | None = None
    tier: LlmTier | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    model_name: str | None = Field(default=None, min_length=1, max_length=160)
    secret_vault_id: uuid.UUID | None = None
    weight: int | None = Field(default=None, ge=0, le=1000)


class LlmEndpointProbeRequest(BaseModel):
    provider: LlmProvider
    base_url: str = Field(min_length=1, max_length=512)
    model_name: str = Field(default="", max_length=160)
    secret_vault_id: uuid.UUID | None = None
    # Ephemeral key for "test before save"; never persisted or logged.
    api_key: str | None = Field(default=None, max_length=4096)


class LlmEndpointProbeOut(BaseModel):
    ok: bool
    latency_ms: int
    status_code: int | None = None
    message: str = ""


class NotificationRule(BaseModel):
    event_types: list[str] = Field(default_factory=list, max_length=20)
    min_severity: Severity | None = None


class NotificationChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    channel_type: NotificationChannelType
    config_json: dict[str, Any] = Field(default_factory=dict)
    secret_vault_id: uuid.UUID | None = None
    is_enabled: bool = True
    rules: list[NotificationRule] = Field(default_factory=list, max_length=20)


class NotificationChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    config_json: dict[str, Any] | None = None
    secret_vault_id: uuid.UUID | None = None
    is_enabled: bool | None = None


class NotificationChannelOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    channel_type: NotificationChannelType
    config_json: dict[str, Any]
    secret_vault_id: uuid.UUID | None
    is_enabled: bool
    created_at: datetime


class NotificationTestRequest(BaseModel):
    title: str = Field(default="NemesisX 测试通知", max_length=200)
    body: str = Field(
        default="这是一条来自 NemesisX 控制面的测试消息（敏感信息已自动脱敏）。",
        max_length=2000,
    )


class DeliveryResult(BaseModel):
    ok: bool
    provider: str
    status_code: int | None = None
    error: str | None = None


class NotificationTestResult(BaseModel):
    ok: bool
    results: list[DeliveryResult] = Field(default_factory=list)


class OverviewEngagementStats(BaseModel):
    total: int
    running: int
    draft: int
    completed: int
    paused: int
    failed: int
    cancelled: int


class OverviewFindingStats(BaseModel):
    total: int
    confirmed: int
    triaging: int
    fixed: int
    by_severity: dict[str, int] = Field(default_factory=dict)


class OverviewTotal(BaseModel):
    total: int


class OverviewPlaybookStats(BaseModel):
    total: int
    verified: int


class OverviewRunnerStats(BaseModel):
    total: int
    online: int


class OverviewOut(BaseModel):
    engagements: OverviewEngagementStats
    findings: OverviewFindingStats
    assets: OverviewTotal
    playbooks: OverviewPlaybookStats
    runners: OverviewRunnerStats
    recent_engagements: list[EngagementOut] = Field(default_factory=list)


class RestoreResult(BaseModel):
    engagement_id: uuid.UUID
    name: str
    assets: int
    checkpoints: int
    findings: int
    evidence_capsules: int
    playbooks: int
    side_questions: int
    retests: int
    blobs: int


class ProblemDetails(BaseModel):
    """RFC 9457 problem document returned for every API error."""

    type: str
    title: str
    status: int
    detail: str
    instance: str | None = None
    code: str | None = None
    request_id: str | None = None
