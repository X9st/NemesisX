"""Pydantic v2 request/response schemas for the v1 API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.domain.enums import (
    AssetDimension,
    AssetSource,
    AssetType,
    CheckpointNodeType,
    EngagementStatus,
    ExplorationBranchSource,
    ExplorationBranchStatus,
    FindingStatus,
    OperationMode,
    SecretType,
    Severity,
    WorkspaceRole,
)
from app.domain.schemas_crud import AssetBulkDeleteOut as AssetBulkDeleteOut  # noqa: E402
from app.domain.schemas_crud import AssetBulkDeleteRequest as AssetBulkDeleteRequest
from app.domain.schemas_crud import AssetUpdate as AssetUpdate
from app.domain.schemas_crud import DeliveryResult as DeliveryResult
from app.domain.schemas_crud import EngagementAttachmentOut as EngagementAttachmentOut
from app.domain.schemas_crud import EngagementDeleteOptions as EngagementDeleteOptions
from app.domain.schemas_crud import EngagementInterventionRequest as EngagementInterventionRequest
from app.domain.schemas_crud import EngagementUpdate as EngagementUpdate
from app.domain.schemas_crud import Envelope as Envelope
from app.domain.schemas_crud import FindingUpdate as FindingUpdate
from app.domain.schemas_crud import LlmEndpointCreate as LlmEndpointCreate
from app.domain.schemas_crud import LlmEndpointOut as LlmEndpointOut
from app.domain.schemas_crud import LlmEndpointProbeOut as LlmEndpointProbeOut
from app.domain.schemas_crud import LlmEndpointProbeRequest as LlmEndpointProbeRequest
from app.domain.schemas_crud import LlmEndpointUpdate as LlmEndpointUpdate
from app.domain.schemas_crud import NotificationChannelCreate as NotificationChannelCreate
from app.domain.schemas_crud import NotificationChannelOut as NotificationChannelOut
from app.domain.schemas_crud import NotificationChannelUpdate as NotificationChannelUpdate
from app.domain.schemas_crud import NotificationRule as NotificationRule
from app.domain.schemas_crud import NotificationTestRequest as NotificationTestRequest
from app.domain.schemas_crud import NotificationTestResult as NotificationTestResult
from app.domain.schemas_crud import PlaybookOut as PlaybookOut
from app.domain.schemas_crud import PlaybookUpdateRequest as PlaybookUpdateRequest
from app.domain.schemas_crud import ProblemDetails as ProblemDetails
from app.domain.schemas_crud import ReplayRequest as ReplayRequest
from app.domain.schemas_crud import ReplayResult as ReplayResult
from app.domain.schemas_crud import ResponseMeta as ResponseMeta
from app.domain.schemas_crud import RestoreResult as RestoreResult
from app.domain.schemas_crud import RetestOut as RetestOut
from app.domain.schemas_crud import RetestRequest as RetestRequest
from app.domain.schemas_crud import RunnerOut as RunnerOut
from app.domain.schemas_crud import RunnerTokenOut as RunnerTokenOut
from app.domain.schemas_crud import RunnerTokenRequest as RunnerTokenRequest
from app.domain.schemas_crud import RunnerUpdate as RunnerUpdate
from app.domain.schemas_crud import SecretUpdate as SecretUpdate
from app.domain.schemas_ext import BuiltinToolOut as BuiltinToolOut
from app.domain.schemas_ext import BuiltinToolUpdate as BuiltinToolUpdate
from app.domain.schemas_ext import CustomToolCreate as CustomToolCreate
from app.domain.schemas_ext import CustomToolOut as CustomToolOut
from app.domain.schemas_ext import CustomToolUpdate as CustomToolUpdate
from app.domain.schemas_ext import McpServerCreate as McpServerCreate
from app.domain.schemas_ext import McpServerOut as McpServerOut
from app.domain.schemas_ext import McpServerUpdate as McpServerUpdate
from app.domain.schemas_ext import McpToolOut as McpToolOut
from app.domain.schemas_ext import SkillCreate as SkillCreate
from app.domain.schemas_ext import SkillOut as SkillOut
from app.domain.schemas_ext import SkillUpdate as SkillUpdate
from app.domain.schemas_planning import EngagementConstraintCreate as EngagementConstraintCreate  # noqa: E402
from app.domain.schemas_planning import EngagementConstraintOut as EngagementConstraintOut
from app.domain.schemas_planning import EngagementConstraintUpdate as EngagementConstraintUpdate
from app.domain.schemas_planning import EngagementGoalCreate as EngagementGoalCreate
from app.domain.schemas_planning import EngagementGoalOut as EngagementGoalOut
from app.domain.schemas_planning import EngagementGoalUpdate as EngagementGoalUpdate
from app.domain.schemas_planning import EngagementScopeRuleCreate as EngagementScopeRuleCreate
from app.domain.schemas_planning import EngagementScopeRuleOut as EngagementScopeRuleOut
from app.domain.schemas_planning import EngagementScopeRuleUpdate as EngagementScopeRuleUpdate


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
    dimension: AssetDimension | None = None


class AssetAggregates(BaseModel):
    total: int
    by_type: dict[str, int]
    by_source: dict[str, int]
    max_risk: float | None
    avg_risk: float | None


class AssetQueryData(BaseModel):
    items: list[AssetOut]
    aggregates: AssetAggregates


class AssetDimensionsOut(BaseModel):
    """Per-hierarchy asset counts for the asset library dimension tabs."""

    total: int
    dimensions: dict[str, int]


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
    # None means "inherit all enabled workspace extensions"; a list (even
    # empty) pins the exact bindings for this engagement.
    skill_ids: list[uuid.UUID] | None = None
    mcp_server_ids: list[uuid.UUID] | None = None
    custom_tool_ids: list[uuid.UUID] | None = None

    @field_validator("safety_policy")
    @classmethod
    def _validate_safety_policy(cls, value: dict[str, Any]) -> dict[str, Any]:
        raw_steps = value.get("max_steps")
        if raw_steps is not None and (
            isinstance(raw_steps, bool) or not isinstance(raw_steps, int) or raw_steps < 0
        ):
            raise ValueError(
                "safety_policy.max_steps must be a non-negative integer (0 = unlimited)"
            )
        for key in ("max_tokens", "token_budget"):
            raw = value.get(key)
            if raw is not None and (
                isinstance(raw, bool) or not isinstance(raw, int) or raw < 0
            ):
                raise ValueError(
                    f"safety_policy.{key} must be a non-negative integer (0 = unlimited)"
                )
        raw_concurrency = value.get("max_concurrency")
        if raw_concurrency is not None and (
            isinstance(raw_concurrency, bool)
            or not isinstance(raw_concurrency, int)
            or not 1 <= raw_concurrency <= 5
        ):
            raise ValueError("safety_policy.max_concurrency must be an integer between 1 and 5")
        raw_branches = value.get("max_branches")
        if raw_branches is not None and (
            isinstance(raw_branches, bool) or not isinstance(raw_branches, int) or raw_branches < 0
        ):
            raise ValueError(
                "safety_policy.max_branches must be a non-negative integer (0 = unlimited)"
            )
        auto_expand = value.get("auto_expand_scope")
        if auto_expand is not None and not isinstance(auto_expand, bool):
            raise ValueError("safety_policy.auto_expand_scope must be a boolean")
        return value


class FindingCounts(BaseModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0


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
    skill_ids: list[uuid.UUID] = Field(default_factory=list)
    mcp_server_ids: list[uuid.UUID] = Field(default_factory=list)
    custom_tool_ids: list[uuid.UUID] = Field(default_factory=list)
    finding_counts: FindingCounts = Field(default_factory=FindingCounts)
    created_at: datetime
    updated_at: datetime


class EngagementControlRequest(BaseModel):
    action: Literal["start", "pause", "resume", "cancel", "archive", "unarchive"]
    # Optional hot token-budget update applied atomically before (re)starting.
    # 0 means unlimited.
    token_budget: int | None = Field(default=None, ge=0, le=1_000_000_000)


class CheckpointOut(_ORMModel):
    id: uuid.UUID
    engagement_id: uuid.UUID
    parent_id: uuid.UUID | None
    branch_name: str
    node_type: CheckpointNodeType
    state_snapshot: dict[str, Any]
    payload: dict[str, Any]
    created_at: datetime


class ExplorationBranchOut(_ORMModel):
    id: uuid.UUID
    engagement_id: uuid.UUID
    branch_name: str
    title: str
    objective: str
    source: ExplorationBranchSource
    status: ExplorationBranchStatus
    priority: int
    wave: int = 1
    steps: int = 0
    summary: str | None = None
    created_at: datetime
    updated_at: datetime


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


class FindingEvidenceRequest(BaseModel):
    """Replayable HTTP request captured when a finding was triggered."""

    method: str = "GET"
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    body: str = ""
    status_code: int | None = None
    evidence_sha256: str | None = None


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
    report_md: str | None = None
    evidence_request: FindingEvidenceRequest | None = None
    evidence_count: int = 0
    created_at: datetime
    updated_at: datetime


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
