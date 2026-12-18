"""Tests for ModelRouter: providers, tiers, retries, health, failover and audit."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import get_vault_cipher
from app.domain.enums import (
    LlmHealthStatus,
    LlmInvocationStatus,
    LlmProvider,
    LlmTier,
    SecretType,
)
from app.domain.models.identity import SecretVault
from app.domain.models.infra import LlmEndpoint, LlmInvocationLog
from app.engine.llm_router import (
    ChatMessage,
    EndpointConfig,
    LLMRequest,
    LLMUnavailableError,
    ModelRouter,
)
from app.infra.db import get_sessionmaker
from tests.helpers import bearer, create_workspace, register

TIER1 = LlmTier.TIER_1_REASONING.value
TIER2 = LlmTier.TIER_2_WORKHORSE.value


def _request(tier: str = TIER1, role: str = "STRATEGIST") -> LLMRequest:
    return LLMRequest(
        tier=tier,
        role=role,
        messages=[
            ChatMessage(role="system", content="sys"),
            ChatMessage(role="user", content="hi"),
        ],
        max_tokens=128,
    )


def _endpoint(provider: str, *, endpoint_id: str = "ep-1", weight: int = 100) -> EndpointConfig:
    return EndpointConfig(
        id=endpoint_id,
        name=f"ep-{provider.lower()}",
        provider=provider,
        tier=TIER1,
        base_url="https://llm.test/v1",
        model_name="model-x",
        api_key="sk-secret",
        weight=weight,
    )


@pytest.mark.parametrize(
    ("provider", "expected_text", "usage"),
    [
        ("OPENAI_COMPAT", "hi-openai", (11, 7)),
        ("ANTHROPIC", "hi-claude", (5, 6)),
        ("GEMINI", "hi-gemini", (3, 4)),
        ("OLLAMA", "hi-ollama", (2, 1)),
    ],
)
async def test_provider_adapters(provider: str, expected_text: str, usage: tuple[int, int]) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        url = str(request.url)
        if provider == "OPENAI_COMPAT":
            assert url.endswith("/chat/completions")
            assert request.headers["authorization"] == "Bearer sk-secret"
            return httpx.Response(
                200,
                json={
                    "model": "gpt-x",
                    "choices": [{"message": {"content": "hi-openai"}}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                },
            )
        if provider == "ANTHROPIC":
            assert url.endswith("/messages")
            assert request.headers["x-api-key"] == "sk-secret"
            assert request.headers["anthropic-version"]
            body = json.loads(request.content)
            assert body["system"] == "sys"
            return httpx.Response(
                200,
                json={
                    "model": "claude-x",
                    "content": [{"type": "text", "text": "hi-claude"}],
                    "usage": {"input_tokens": 5, "output_tokens": 6},
                },
            )
        if provider == "GEMINI":
            assert url.endswith("/models/model-x:generateContent")
            body = json.loads(request.content)
            assert body["contents"][0]["parts"][0]["text"] == "hi"
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "hi-gemini"}]}}],
                    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 4},
                },
            )
        assert url.endswith("/api/chat")
        body = json.loads(request.content)
        assert body["stream"] is False
        return httpx.Response(
            200,
            json={
                "model": "llama",
                "message": {"content": "hi-ollama"},
                "prompt_eval_count": 2,
                "eval_count": 1,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        router = ModelRouter(
            [_endpoint(provider)],
            http_client=client,
            audit_hook=lambda record: _noop_hook(record),
        )
        response = await router.complete(_request())
    assert response.content == expected_text
    assert response.provider == provider
    assert (response.usage.prompt_tokens, response.usage.completion_tokens) == usage
    assert len(captured) == 1


async def _noop_hook(record: Any) -> str | None:
    del record
    return None


async def test_tier_routing_and_weight_order() -> None:
    called: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(request.headers.get("x-endpoint", ""))
        model = json.loads(request.content)["model"]
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": f"from-{model}"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 2},
            },
        )

    endpoints = [
        EndpointConfig(
            "low", "low", "OPENAI_COMPAT", TIER1, "https://llm.test/v1", "low-model", weight=10
        ),
        EndpointConfig(
            "high", "high", "OPENAI_COMPAT", TIER1, "https://llm.test/v1", "high-model", weight=200
        ),
        EndpointConfig(
            "tier2", "tier2", "OPENAI_COMPAT", TIER2, "https://llm.test/v1", "t2-model", weight=999
        ),
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        router = ModelRouter(endpoints, http_client=client)
        response = await router.complete(_request(TIER1))
        tier2 = await router.complete(_request(TIER2))
    assert response.endpoint_id == "high"
    assert response.content == "from-high-model"
    assert tier2.endpoint_id == "tier2"
    assert len(called) == 2


async def test_retry_with_jittered_backoff_and_rate_limit_audit() -> None:
    sleeps: list[float] = []
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts <= 2:
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok-after-retry"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 5},
            },
        )

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    records: list[Any] = []

    async def audit(record: Any) -> str | None:
        records.append(record)
        return None

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        router = ModelRouter(
            [_endpoint("OPENAI_COMPAT")],
            http_client=client,
            sleep=fake_sleep,
            random_fn=lambda: 0.0,
            backoff_base=1.0,
            audit_hook=audit,
        )
        result = await router.complete(_request())
    assert result.content == "ok-after-retry"
    assert attempts == 3
    assert sleeps == [0.5, 1.0]
    assert result.retry_delays == [0.5, 1.0]
    statuses = [record.status for record in records]
    assert statuses == ["RATE_LIMITED", "RATE_LIMITED", "SUCCESS"]
    assert records[-1].prompt_tokens == 4 and records[-1].completion_tokens == 5
    assert records[0].error_code == "rate_limited"
    assert records[-1].role == "STRATEGIST"


async def test_retry_stops_after_two_retries_and_fails_over() -> None:
    calls: dict[str, int] = {"A": 0, "B": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        key = "A" if model == "model-A" else "B"
        calls[key] += 1
        if key == "A":
            return httpx.Response(503, json={"error": "down"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "backup-ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    endpoint_a = EndpointConfig(
        "A", "A", "OPENAI_COMPAT", TIER1, "https://llm.test/v1", "model-A", weight=200
    )
    endpoint_b = EndpointConfig(
        "B", "B", "OPENAI_COMPAT", TIER1, "https://llm.test/v1", "model-B", weight=100
    )
    audit: list[Any] = []

    async def hook(record: Any) -> str | None:
        audit.append(record)
        return None

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        router = ModelRouter(
            [endpoint_a, endpoint_b],
            http_client=client,
            sleep=fake_sleep,
            random_fn=lambda: 1.0,
            backoff_base=1.0,
            audit_hook=hook,
        )
        response = await router.complete(_request())
    assert response.endpoint_id == "B"
    assert response.content == "backup-ok"
    assert calls == {"A": 3, "B": 1}
    assert sleeps == [1.0, 2.0]
    assert [row.status for row in audit] == ["ERROR", "ERROR", "ERROR", "SUCCESS"]
    assert audit[0].endpoint_id == "A" and audit[-1].endpoint_id == "B"


async def test_degrade_after_consecutive_failures_and_cooldown_recovery() -> None:
    clock = {"now": 1000.0}
    fail_a = {"active": True}
    calls = {"A": 0, "B": 0}
    audit: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        key = "A" if model == "model-A" else "B"
        calls[key] += 1
        if key == "A" and fail_a["active"]:
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": f"from-{key}"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    async def fake_sleep(_delay: float) -> None:
        return None

    async def hook(record: Any) -> str | None:
        audit.append(record)
        return None

    endpoint_a = EndpointConfig(
        "A", "A", "OPENAI_COMPAT", TIER1, "https://llm.test/v1", "model-A", weight=200
    )
    endpoint_b = EndpointConfig(
        "B", "B", "OPENAI_COMPAT", TIER1, "https://llm.test/v1", "model-B", weight=100
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        router = ModelRouter(
            [endpoint_a, endpoint_b],
            http_client=client,
            sleep=fake_sleep,
            now=lambda: clock["now"],
            random_fn=lambda: 0.0,
            backoff_base=0.1,
            audit_hook=hook,
            degrade_threshold=3,
            cooldown_seconds=60.0,
        )
        for _ in range(3):
            result = await router.complete(_request())
            assert result.endpoint_id == "B"
        snapshot = router.health_snapshot()["A"]
        assert snapshot["degraded"] is True
        assert snapshot["consecutive_failures"] == 3
        assert calls["A"] == 9  # 3 calls * (1 + 2 retries)
        # While degraded, A is skipped entirely.
        clock["now"] = 1059.0
        result = await router.complete(_request())
        assert result.endpoint_id == "B"
        assert calls["A"] == 9
        # After cooldown A becomes eligible and recovers on success.
        fail_a["active"] = False
        clock["now"] = 1061.0
        result = await router.complete(_request())
        assert result.endpoint_id == "A"
        assert router.health_snapshot()["A"]["degraded"] is False
        assert router.health_snapshot()["A"]["consecutive_failures"] == 0
    assert any(row.status == "SUCCESS" and row.endpoint_id == "A" for row in audit)
    assert any(row.status == "ERROR" and row.endpoint_id == "A" for row in audit)


async def test_all_endpoints_fail_raises_unavailable() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    async def fake_sleep(_delay: float) -> None:
        return None

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        router = ModelRouter(
            [_endpoint("OPENAI_COMPAT")],
            http_client=client,
            sleep=fake_sleep,
        )
        with pytest.raises(LLMUnavailableError, match="all LLM endpoints failed"):
            await router.complete(_request())


async def test_db_endpoints_audit_logs_and_degrade_persistence(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token, _ = await register(client, "router-admin@example.com")
    workspace = await create_workspace(client, admin_token, "Router WS")
    workspace_id = uuid.UUID(workspace["id"])

    secret = SecretVault(
        workspace_id=workspace_id,
        name="llm-key",
        secret_type=SecretType.LLM_KEY,
        encrypted_payload=get_vault_cipher(Settings().vault_master_key).encrypt(
            json.dumps({"api_key": "sk-from-vault"})
        ),
        meta={},
    )
    db_session.add(secret)
    await db_session.flush()
    endpoint_a = LlmEndpoint(
        workspace_id=workspace_id,
        name="primary",
        provider=LlmProvider.OPENAI_COMPAT,
        tier=LlmTier.TIER_1_REASONING,
        base_url="https://llm.test/v1",
        model_name="model-A",
        secret_vault_id=secret.id,
        weight=200,
    )
    endpoint_b = LlmEndpoint(
        workspace_id=workspace_id,
        name="backup",
        provider=LlmProvider.OPENAI_COMPAT,
        tier=LlmTier.TIER_1_REASONING,
        base_url="https://llm.test/v1",
        model_name="model-B",
        secret_vault_id=secret.id,
        weight=100,
    )
    db_session.add_all([endpoint_a, endpoint_b])
    await db_session.commit()
    endpoint_b_id = endpoint_b.id

    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        model = json.loads(request.content)["model"]
        if model == "model-A":
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "db-backup-ok"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 6},
            },
        )

    async def fake_sleep(_delay: float) -> None:
        return None

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        router = ModelRouter(
            session_factory=get_sessionmaker(),
            http_client=mock_client,
            sleep=fake_sleep,
            random_fn=lambda: 0.0,
            backoff_base=0.1,
            degrade_threshold=3,
            cooldown_seconds=60.0,
        )
        request = LLMRequest(
            tier=TIER1,
            role="VERIFIER",
            messages=[ChatMessage(role="system", content="sys")],
            max_tokens=64,
            workspace_id=workspace_id,
            engagement_id=None,
        )
        for _ in range(3):
            response = await router.complete(request)
            assert response.endpoint_id == str(endpoint_b_id)
            assert response.content == "db-backup-ok"
        await router.aclose()

    assert all(auth == "Bearer sk-from-vault" for auth in seen_auth)

    await db_session.refresh(endpoint_a)
    await db_session.refresh(endpoint_b)
    refreshed_a = endpoint_a
    assert refreshed_a is not None
    assert refreshed_a.health_status is LlmHealthStatus.DEGRADED
    assert refreshed_a.cooldown_until is not None
    refreshed_b = endpoint_b
    assert refreshed_b is not None and refreshed_b.health_status is LlmHealthStatus.HEALTHY

    logs = (
        (
            await db_session.execute(
                select(LlmInvocationLog)
                .where(LlmInvocationLog.workspace_id == workspace_id)
                .order_by(LlmInvocationLog.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    assert len(logs) == 12  # 3 calls * (3 failed A attempts + 1 success B)
    statuses = [row.status for row in logs]
    assert statuses.count(LlmInvocationStatus.SUCCESS) == 3
    assert statuses.count(LlmInvocationStatus.ERROR) == 9
    assert all(row.role.value == "VERIFIER" for row in logs)
    success_rows = [row for row in logs if row.status is LlmInvocationStatus.SUCCESS]
    assert all(row.prompt_tokens == 9 and row.completion_tokens == 6 for row in success_rows)
    assert all(row.endpoint_id == endpoint_b_id for row in success_rows)
    assert bearer(admin_token)
