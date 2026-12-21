"""Tests for prompt-cache usage parsing, accumulation and exposure."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.domain.enums import CheckpointNodeType, LlmTier
from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.checkpoint_events import checkpoint_event_data
from app.engine.llm_router import (
    EndpointConfig,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    ModelRouter,
)
from app.engine.orchestrator_lifecycle import OrchestratorLifecycleMixin
from app.engine.state import CheckpointStateSnapshot
from app.notify.redaction import is_sensitive_key, redact_mapping

TIER1 = LlmTier.TIER_1_REASONING.value


def _request() -> LLMRequest:
    return LLMRequest(tier=TIER1, role="STRATEGIST", messages=[], max_tokens=16)


def _endpoint(provider: str) -> EndpointConfig:
    return EndpointConfig(
        id="ep-cache",
        name="ep-cache",
        provider=provider,
        tier=TIER1,
        base_url="https://llm.test/v1",
        model_name="model-x",
        api_key="sk-test",
    )


@pytest.mark.parametrize(
    ("provider", "usage", "expected"),
    [
        (
            "OPENAI_COMPAT",
            {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "prompt_tokens_details": {"cached_tokens": 64},
            },
            (100, 64, 20),
        ),
        (
            "OPENAI_COMPAT",
            {"prompt_tokens": 80, "completion_tokens": 10, "prompt_cache_hit_tokens": 48},
            (80, 48, 10),
        ),
        (
            "OPENAI_COMPAT",
            {
                "prompt_tokens": 70,
                "completion_tokens": 9,
                "prompt_tokens_details": {},
                "prompt_cache_hit_tokens": 33,
            },
            (70, 33, 9),
        ),
        (
            "OPENAI_COMPAT",
            {"prompt_tokens": 40, "completion_tokens": 5},
            (40, 0, 5),
        ),
        (
            "ANTHROPIC",
            {
                "input_tokens": 90,
                "output_tokens": 15,
                "cache_read_input_tokens": 32,
            },
            (90, 32, 15),
        ),
        (
            "ANTHROPIC",
            {"input_tokens": 12, "output_tokens": 3},
            (12, 0, 3),
        ),
    ],
)
async def test_provider_usage_parses_cached_tokens(
    provider: str, usage: dict[str, Any], expected: tuple[int, int, int]
) -> None:
    records: list[Any] = []

    async def audit(record: Any) -> str | None:
        records.append(record)
        return None

    def handler(_req: httpx.Request) -> httpx.Response:
        if provider == "ANTHROPIC":
            payload: dict[str, Any] = {
                "model": "claude-x",
                "content": [{"type": "text", "text": "ok"}],
                "usage": usage,
            }
        else:
            payload = {
                "model": "gpt-x",
                "choices": [{"message": {"content": "ok"}}],
                "usage": usage,
            }
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        router = ModelRouter([_endpoint(provider)], http_client=client, audit_hook=audit)
        response = await router.complete(_request())

    prompt, cached, completion = expected
    assert response.usage.prompt_tokens == prompt
    assert response.usage.cached_tokens == cached
    assert response.usage.completion_tokens == completion
    assert response.usage.total_tokens == prompt + completion
    assert len(records) == 1
    assert records[0].cached_tokens == cached


def test_add_usage_accumulates_cached_tokens() -> None:
    snapshot = CheckpointStateSnapshot(
        branch_token_usage=10,
        branch_input_tokens=6,
        branch_cached_tokens=2,
        branch_output_tokens=4,
    )
    engagement = Engagement(
        workspace_id=uuid.uuid4(),
        name="cache accumulation",
        token_usage={
            "prompt_tokens": 6,
            "input_tokens": 6,
            "cached_tokens": 2,
            "completion_tokens": 4,
            "output_tokens": 4,
            "total_tokens": 10,
        },
    )
    response = LLMResponse(
        content="ok",
        endpoint_id="ep-cache",
        provider="OPENAI_COMPAT",
        model="model-x",
        usage=LLMUsage(prompt_tokens=30, completion_tokens=8, cached_tokens=12),
        latency_ms=3,
    )

    OrchestratorLifecycleMixin._add_usage(snapshot, engagement, response)

    assert engagement.token_usage == {
        "prompt_tokens": 36,
        "input_tokens": 36,
        "cached_tokens": 14,
        "completion_tokens": 12,
        "output_tokens": 12,
        "total_tokens": 48,
    }
    assert snapshot.branch_token_usage == 48
    assert snapshot.branch_input_tokens == 36
    assert snapshot.branch_cached_tokens == 14
    assert snapshot.branch_output_tokens == 12


def test_checkpoint_event_exposes_cached_tokens() -> None:
    snapshot = CheckpointStateSnapshot(
        branch_token_usage=48,
        branch_input_tokens=36,
        branch_cached_tokens=14,
        branch_output_tokens=12,
    )
    node = CheckpointNode(
        engagement_id=uuid.uuid4(),
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot=snapshot.model_dump(mode="json"),
        payload={},
    )

    data = checkpoint_event_data(node)

    assert data["token_usage"] == {
        "input_tokens": 36,
        "cached_tokens": 14,
        "output_tokens": 12,
        "total_tokens": 48,
    }
    assert data["state_snapshot"]["branch_cached_tokens"] == 14


def test_redaction_preserves_cached_tokens() -> None:
    raw = {
        "token_usage": {
            "input_tokens": 36,
            "cached_tokens": 14,
            "output_tokens": 12,
            "total_tokens": 48,
        }
    }
    assert redact_mapping(raw) == raw
    assert not is_sensitive_key("cached_tokens")
