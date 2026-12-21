"""Shared types for the LLM router and provider adapters."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

ANTHROPIC_VERSION = "2023-06-01"


class LLMUnavailableError(RuntimeError):
    """Raised when every endpoint for the requested tier is exhausted."""


class ProviderCallError(Exception):
    """Normalized provider failure carrying retry/rate-limit semantics."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "provider_error",
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: str
    content: str


@dataclass(slots=True)
class LLMRequest:
    tier: str
    role: str = "STRATEGIST"
    messages: list[ChatMessage] = field(default_factory=list)
    temperature: float = 0.0
    max_tokens: int = 1024
    workspace_id: uuid.UUID | None = None
    engagement_id: uuid.UUID | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LLMUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    # Prompt-cache hits reported by the provider (subset of prompt_tokens).
    cached_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(slots=True)
class LLMResponse:
    content: str
    endpoint_id: str
    provider: str
    model: str
    usage: LLMUsage
    latency_ms: int
    invocation_log_ids: list[str] = field(default_factory=list)
    retry_delays: list[float] = field(default_factory=list)


@dataclass(slots=True)
class EndpointConfig:
    id: str
    name: str
    provider: str = "OPENAI_COMPAT"
    tier: str = "TIER_2_WORKHORSE"
    base_url: str = ""
    model_name: str = ""
    api_key: str | None = None
    weight: int = 100


@dataclass(slots=True)
class LLMInvocationRecord:
    workspace_id: uuid.UUID | None
    engagement_id: uuid.UUID | None
    endpoint_id: str
    role: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: Decimal
    latency_ms: int
    status: str
    error_code: str | None = None
    redacted_summary: dict[str, Any] = field(default_factory=dict)
    cached_tokens: int = 0


@dataclass(slots=True)
class ProviderOutput:
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    model: str = ""


SleepFunc = Callable[[float], Awaitable[None]]
AuditHook = Callable[[LLMInvocationRecord], Awaitable[str | None]]
