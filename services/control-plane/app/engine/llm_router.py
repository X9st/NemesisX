"""ModelRouter: tiered multi-provider LLM routing, health and audit logging."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.crypto import VaultCryptoError, get_vault_cipher
from app.domain.enums import (
    LlmHealthStatus,
    LlmInvocationRole,
    LlmInvocationStatus,
    LlmTier,
)
from app.domain.models.identity import SecretVault
from app.domain.models.infra import LlmEndpoint, LlmInvocationLog
from app.engine.llm_providers import PROVIDERS as _PROVIDERS
from app.engine.llm_types import (
    AuditHook,
    ChatMessage,
    EndpointConfig,
    LLMInvocationRecord,
    LLMRequest,
    LLMResponse,
    LLMUnavailableError,
    LLMUsage,
    ProviderCallError,
    ProviderOutput,
    SleepFunc,
)

__all__ = [
    "ChatMessage",
    "EndpointConfig",
    "LLMInvocationRecord",
    "LLMRequest",
    "LLMResponse",
    "LLMUnavailableError",
    "LLMUsage",
    "ModelRouter",
    "ProviderCallError",
    "ProviderOutput",
]


@dataclass(slots=True)
class _EndpointState:
    window: deque[tuple[bool, int]] = field(default_factory=deque)
    consecutive_failures: int = 0
    degraded_until: float = 0.0
    total_success: int = 0
    total_failures: int = 0

    def snapshot(self, window_size: int) -> dict[str, Any]:
        samples = list(self.window)[-window_size:]
        total = len(samples)
        failures = sum(1 for ok, _ in samples if not ok)
        latencies = sorted(latency for _, latency in samples)
        p95 = (
            latencies[max(0, min(len(latencies) - 1, int(len(latencies) * 0.95) - 1))]
            if latencies
            else 0
        )
        return {
            "window_size": total,
            "error_rate": round(failures / total, 4) if total else 0.0,
            "p95_latency_ms": p95,
            "consecutive_failures": self.consecutive_failures,
            "degraded": self.degraded_until > 0.0,
            "total_success": self.total_success,
            "total_failures": self.total_failures,
        }


class ModelRouter:
    """Routes LLM calls by tier with retries, failover and health tracking."""

    def __init__(
        self,
        endpoints: list[EndpointConfig] | None = None,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        http_client: httpx.AsyncClient | None = None,
        audit_hook: AuditHook | None = None,
        sleep: SleepFunc | None = None,
        random_fn: Callable[[], float] | None = None,
        now: Callable[[], float] | None = None,
        max_retries: int = 2,
        backoff_base: float = 1.0,
        cooldown_seconds: float = 60.0,
        degrade_threshold: int = 3,
        window_size: int = 20,
    ) -> None:
        self._static_endpoints = list(endpoints or [])
        self._session_factory = session_factory
        self._client = http_client
        self._owns_client = False
        self._audit_hook = audit_hook
        self._sleep: SleepFunc = sleep or asyncio.sleep
        self._random_fn: Callable[[], float] = random_fn or (lambda: 1.0)
        self._now: Callable[[], float] = now or time.monotonic
        self._backoff_base: float = backoff_base
        self._cooldown_seconds: float = cooldown_seconds
        self._degrade_threshold: int = degrade_threshold
        self._window_size: int = window_size
        self._max_retries: int = max_retries
        self._states: dict[str, _EndpointState] = {}

    # -- public API -------------------------------------------------------
    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
            self._owns_client = False

    def _client_or_create(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=60.0)
            self._owns_client = True
        return self._client

    def health_snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            endpoint_id: state.snapshot(self._window_size)
            for endpoint_id, state in self._states.items()
        }

    async def complete(self, request: LLMRequest) -> LLMResponse:
        endpoints = await self._resolve_endpoints(request)
        if not endpoints:
            raise LLMUnavailableError(f"no LLM endpoints configured for tier {request.tier!r}")
        errors: list[str] = []
        for endpoint in endpoints:
            if not self._eligible(endpoint):
                errors.append(f"{endpoint.id}:degraded")
                continue
            try:
                output, latency_ms, delays = await self._invoke_with_retries(endpoint, request)
            except ProviderCallError as exc:
                self._record_failure(endpoint, latency_ms=0)
                await self._sync_endpoint_health(endpoint)
                errors.append(f"{endpoint.id}:{exc.code}")
                continue

            self._record_success(endpoint, latency_ms)
            await self._sync_endpoint_health(endpoint)
            log_id = await self._audit_success(endpoint, request, output, latency_ms)
            return LLMResponse(
                content=output.content,
                endpoint_id=endpoint.id,
                provider=endpoint.provider,
                model=output.model or endpoint.model_name,
                usage=LLMUsage(
                    prompt_tokens=output.prompt_tokens,
                    completion_tokens=output.completion_tokens,
                    cached_tokens=output.cached_tokens,
                ),
                latency_ms=latency_ms,
                invocation_log_ids=[log_id] if log_id else [],
                retry_delays=delays,
            )
        raise LLMUnavailableError(
            f"all LLM endpoints failed for tier {request.tier!r}: {'; '.join(errors)}"
        )

    # -- endpoint selection ----------------------------------------------
    async def _resolve_endpoints(self, request: LLMRequest) -> list[EndpointConfig]:
        if self._static_endpoints:
            endpoints = [
                endpoint for endpoint in self._static_endpoints if endpoint.tier == request.tier
            ]
        elif self._session_factory is not None and request.workspace_id is not None:
            endpoints = await self._load_db_endpoints(request.workspace_id, request.tier)
        else:
            endpoints = []
        return sorted(endpoints, key=lambda item: item.weight, reverse=True)

    async def _load_db_endpoints(self, workspace_id: uuid.UUID, tier: str) -> list[EndpointConfig]:
        assert self._session_factory is not None
        try:
            tier_enum = LlmTier(tier)
        except ValueError:
            return []
        async with self._session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(LlmEndpoint)
                        .where(
                            LlmEndpoint.tier == tier_enum,
                            LlmEndpoint.health_status != LlmHealthStatus.DISABLED,
                            LlmEndpoint.deleted_at.is_(None),
                            or_(
                                LlmEndpoint.workspace_id == workspace_id,
                                LlmEndpoint.workspace_id.is_(None),
                            ),
                        )
                        .order_by(LlmEndpoint.weight.desc())
                    )
                )
                .scalars()
                .all()
            )
            configs: list[EndpointConfig] = []
            for row in rows:
                api_key: str | None = None
                if row.secret_vault_id is not None:
                    secret = await session.get(SecretVault, row.secret_vault_id)
                    if secret is not None:
                        api_key = self._decrypt_api_key(secret.encrypted_payload)
                configs.append(
                    EndpointConfig(
                        id=str(row.id),
                        name=row.name,
                        provider=row.provider.value,
                        tier=row.tier.value,
                        base_url=row.base_url,
                        model_name=row.model_name,
                        api_key=api_key,
                        weight=row.weight,
                    )
                )
            return configs

    @staticmethod
    def _decrypt_api_key(encrypted_payload: str) -> str | None:
        try:
            plaintext = get_vault_cipher(get_settings().vault_master_key).decrypt(encrypted_payload)
            payload = json.loads(plaintext)
        except (VaultCryptoError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        for key in ("api_key", "key", "token", "value"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value
        return None

    # -- health & retry ---------------------------------------------------
    def _state(self, endpoint_id: str) -> _EndpointState:
        state = self._states.get(endpoint_id)
        if state is None:
            state = _EndpointState()
            self._states[endpoint_id] = state
        return state

    def _eligible(self, endpoint: EndpointConfig) -> bool:
        state = self._states.get(endpoint.id)
        if state is None or state.degraded_until <= 0.0:
            return True
        return self._now() >= state.degraded_until

    def _backoff_delay(self, attempt: int) -> float:
        base: float = self._backoff_base * float(2**attempt)
        jitter: float = max(0.0, min(1.0, float(self._random_fn())))
        return base * (0.5 + 0.5 * jitter)

    async def _invoke_with_retries(
        self, endpoint: EndpointConfig, request: LLMRequest
    ) -> tuple[ProviderOutput, int, list[float]]:
        adapter = _PROVIDERS.get(endpoint.provider)
        if adapter is None:
            raise ProviderCallError(
                f"unsupported provider {endpoint.provider!r}",
                code="unsupported_provider",
                retryable=False,
            )
        delays: list[float] = []
        attempt = 0
        while True:
            started = self._now()
            try:
                output = await adapter(endpoint, request, self._client_or_create())
            except ProviderCallError as exc:
                latency_ms = int((self._now() - started) * 1000)
                status = (
                    LlmInvocationStatus.RATE_LIMITED
                    if exc.status_code == 429
                    else LlmInvocationStatus.ERROR
                )
                await self._audit(
                    LLMInvocationRecord(
                        workspace_id=request.workspace_id,
                        engagement_id=request.engagement_id,
                        endpoint_id=endpoint.id,
                        role=request.role,
                        prompt_tokens=0,
                        completion_tokens=0,
                        estimated_cost_usd=Decimal("0"),
                        latency_ms=latency_ms,
                        status=status.value,
                        error_code=exc.code,
                        redacted_summary={
                            "model": endpoint.model_name,
                            "tier": request.tier,
                            "attempt": attempt + 1,
                            "prompt_role": request.metadata.get("prompt_role"),
                            "prompt_version": request.metadata.get("prompt_version"),
                        },
                    )
                )
                if exc.retryable and attempt < self._max_retries:
                    delay = self._backoff_delay(attempt)
                    delays.append(delay)
                    await self._sleep(delay)
                    attempt += 1
                    continue
                raise
            latency_ms = int((self._now() - started) * 1000)
            return output, latency_ms, delays

    def _record_success(self, endpoint: EndpointConfig, latency_ms: int) -> None:
        state = self._state(endpoint.id)
        state.total_success += 1
        state.consecutive_failures = 0
        state.degraded_until = 0.0
        state.window.append((True, latency_ms))
        while len(state.window) > self._window_size:
            state.window.popleft()

    def _record_failure(self, endpoint: EndpointConfig, *, latency_ms: int = 0) -> None:
        state = self._state(endpoint.id)
        state.total_failures += 1
        state.consecutive_failures += 1
        state.window.append((False, latency_ms))
        while len(state.window) > self._window_size:
            state.window.popleft()
        if state.consecutive_failures >= self._degrade_threshold:
            state.degraded_until = self._now() + self._cooldown_seconds

    async def _sync_endpoint_health(self, endpoint: EndpointConfig) -> None:
        if self._session_factory is None:
            return
        try:
            endpoint_uuid = uuid.UUID(endpoint.id)
        except ValueError:
            return
        state = self._states.get(endpoint.id)
        degraded = bool(state and state.degraded_until > 0.0 and self._now() < state.degraded_until)
        try:
            async with self._session_factory() as session:
                row = await session.get(LlmEndpoint, endpoint_uuid)
                if row is None:
                    return
                if degraded:
                    row.health_status = LlmHealthStatus.DEGRADED
                    row.cooldown_until = datetime.now(UTC) + timedelta(
                        seconds=self._cooldown_seconds
                    )
                else:
                    row.health_status = LlmHealthStatus.HEALTHY
                    row.cooldown_until = None
                await session.commit()
        except Exception:  # pragma: no cover - observability best effort
            pass

    # -- auditing ---------------------------------------------------------
    async def _audit(self, record: LLMInvocationRecord) -> str | None:
        if self._audit_hook is not None:
            return await self._audit_hook(record)
        if self._session_factory is None or record.workspace_id is None:
            return None
        try:
            endpoint_uuid = uuid.UUID(record.endpoint_id)
        except ValueError:
            return None
        try:
            async with self._session_factory() as session:
                row = LlmInvocationLog(
                    workspace_id=record.workspace_id,
                    engagement_id=record.engagement_id,
                    endpoint_id=endpoint_uuid,
                    role=LlmInvocationRole(record.role),
                    prompt_tokens=record.prompt_tokens,
                    completion_tokens=record.completion_tokens,
                    estimated_cost_usd=record.estimated_cost_usd,
                    latency_ms=record.latency_ms,
                    status=LlmInvocationStatus(record.status),
                    error_code=record.error_code,
                    redacted_summary=record.redacted_summary,
                )
                session.add(row)
                await session.commit()
                return str(row.id)
        except Exception:  # pragma: no cover - audit failure must not break calls
            return None

    async def _audit_success(
        self,
        endpoint: EndpointConfig,
        request: LLMRequest,
        output: ProviderOutput,
        latency_ms: int,
    ) -> str | None:
        return await self._audit(
            LLMInvocationRecord(
                workspace_id=request.workspace_id,
                engagement_id=request.engagement_id,
                endpoint_id=endpoint.id,
                role=request.role,
                prompt_tokens=output.prompt_tokens,
                completion_tokens=output.completion_tokens,
                cached_tokens=output.cached_tokens,
                estimated_cost_usd=Decimal("0"),
                latency_ms=latency_ms,
                status=LlmInvocationStatus.SUCCESS.value,
                redacted_summary={
                    "model": output.model or endpoint.model_name,
                    "tier": request.tier,
                    "messages": len(request.messages),
                    "provider": endpoint.provider,
                    "prompt_role": request.metadata.get("prompt_role"),
                    "prompt_version": request.metadata.get("prompt_version"),
                },
            )
        )
