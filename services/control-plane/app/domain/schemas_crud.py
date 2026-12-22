"""Milestone 4 schemas plus CRUD update/delete request models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.enums import (
    AssetType,
    LlmHealthStatus,
    LlmProvider,
    LlmTier,
    NotificationChannelType,
    OperationMode,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    RunnerStatus,
    Severity,
)


class _ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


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
    runner_selector: dict[str, str] | None = None
    safety_policy: dict[str, Any] | None = None
    skill_ids: list[uuid.UUID] | None = None
    mcp_server_ids: list[uuid.UUID] | None = None
    custom_tool_ids: list[uuid.UUID] | None = None

    @field_validator("runner_selector")
    @classmethod
    def _validate_runner_selector(
        cls, value: dict[str, str] | None
    ) -> dict[str, str] | None:
        if value is None:
            return None
        cleaned: dict[str, str] = {}
        for raw_key, raw_val in value.items():
            key = str(raw_key).strip()
            val = str(raw_val).strip()
            if not key or len(key) > 80:
                raise ValueError("runner_selector keys must be 1-80 characters")
            if not val or len(val) > 160:
                raise ValueError("runner_selector values must be 1-160 characters")
            cleaned[key] = val
        return cleaned

    @field_validator("safety_policy")
    @classmethod
    def _validate_safety_policy(
        cls, value: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        if value is None:
            return None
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
        note = value.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > 4000):
            raise ValueError("safety_policy.note must be a string up to 4000 characters")
        return value


class EngagementDeleteOptions(BaseModel):
    """Optional related-data cleanup switches for DELETE /engagements/{id}."""

    delete_assets: bool = False
    delete_findings: bool = False
    delete_playbooks: bool = False
    delete_evidence: bool = False
    delete_llm_logs: bool = False


class EngagementAttachmentOut(_ORMModel):
    """Metadata of a file uploaded to the workbench command input."""

    id: uuid.UUID
    engagement_id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    text_excerpt: str | None
    created_at: datetime


class EngagementInterventionRequest(BaseModel):
    """Operator instruction injected into the active branch / draft start."""

    instruction: str = Field(min_length=1, max_length=4000)
    branch_name: str | None = Field(default=None, max_length=120)
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class AssetUpdate(BaseModel):
    asset_type: AssetType | None = None
    identifier: str | None = Field(default=None, min_length=1, max_length=2048)
    port: int | None = Field(default=None, ge=0, le=65535)
    tech_stack: list[str] | None = Field(default=None, max_length=100)
    tags: list[str] | None = Field(default=None, max_length=100)
    risk_score: float | None = Field(default=None, ge=0.0, le=10.0)


class AssetBulkDeleteRequest(BaseModel):
    asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


class AssetBulkDeleteOut(BaseModel):
    deleted: int
    ids: list[uuid.UUID] = Field(default_factory=list)


class FindingUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    severity: Severity | None = None
    cvss_score: float | None = Field(default=None, ge=0.0, le=10.0)
    description_md: str | None = Field(default=None, max_length=50_000)
    remediation_md: str | None = Field(default=None, max_length=50_000)


class SecretUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    payload: dict[str, Any] | None = Field(default=None, min_length=1)
    metadata: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _require_change(self) -> SecretUpdate:
        if self.name is None and self.payload is None and self.metadata is None:
            raise ValueError("at least one of name, payload or metadata is required")
        return self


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


class RunnerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    labels: dict[str, str] | None = None

    @field_validator("labels")
    @classmethod
    def _validate_labels(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        cleaned: dict[str, str] = {}
        for raw_key, raw_val in value.items():
            key = str(raw_key).strip()
            val = str(raw_val).strip()
            if not key or len(key) > 80:
                raise ValueError("label keys must be 1-80 characters")
            if len(val) > 200:
                raise ValueError("label values must be at most 200 characters")
            cleaned[key] = val
        return cleaned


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
    health_status: LlmHealthStatus | None = None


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
    rules: list[NotificationRule] | None = Field(default=None, max_length=20)


class NotificationChannelOut(_ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    channel_type: NotificationChannelType
    config_json: dict[str, Any]
    secret_vault_id: uuid.UUID | None
    is_enabled: bool
    rules: list[NotificationRule] = Field(default_factory=list)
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
