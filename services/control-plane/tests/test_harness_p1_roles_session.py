"""Regression tests for P1 harness hardening (schemas, session, budget, evidence)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from app.domain.enums import (
    CheckpointNodeType,
    EngagementStatus,
    LlmProvider,
    LlmTier,
)
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.infra import LlmEndpoint, LlmInvocationLog
from app.engine.checkpoint_events import checkpoint_event_data
from app.engine.llm_router import ChatMessage, LLMRequest, ModelRouter
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.role_outputs import (
    OperatorChoice,
    StrategistDecision,
    VerifierVerdict,
)
from app.engine.runner_bridge import ReplayOutcome
from app.engine.state import CheckpointStateSnapshot
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


def _orchestrator(router: Any, gateway: Any, **config: Any) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(**config),
    )


async def _create_engagement(
    client: AsyncClient,
    email: str,
    *,
    mode: str = "ACTIVE_VERIFY",
    safety_policy: dict[str, Any] | None = None,
) -> tuple[str, str, uuid.UUID]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "P1 Harness WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "P1 Harness Engagement",
            "description": "Test https://target.example",
            "operation_mode": mode,
            "safety_policy": safety_policy or {},
            "skill_ids": [],
            "mcp_server_ids": [],
            "custom_tool_ids": [],
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], uuid.UUID(response.json()["data"]["id"])


def test_role_output_schemas_validate_actions_and_required_fields() -> None:
    with pytest.raises(ValidationError):
        StrategistDecision.model_validate({"action": "bogus", "task": "x"})
    with pytest.raises(ValidationError):
        StrategistDecision.model_validate({"action": "assign"})
    with pytest.raises(ValidationError):
        StrategistDecision.model_validate({"action": "dispatch", "branches": []})
    with pytest.raises(ValidationError):
        OperatorChoice.model_validate({"tool": "replay_http"})
    with pytest.raises(ValidationError):
        VerifierVerdict.model_validate({"confirmed": True, "confidence": 0.9})

    decision = StrategistDecision.model_validate(
        {"action": "DISPATCH", "branches": [{"title": "前端 JS 分析"}]}
    )
    payload = decision.normalized_payload()
    assert payload["action"] == "dispatch"
    assert payload["branches"] == [{"title": "前端 JS 分析", "objective": "前端 JS 分析"}]


async def test_dirty_json_and_schema_error_trigger_repair_turn_then_succeed(
    client: AsyncClient,
) -> None:
    _token, _ws, engagement_id = await _create_engagement(
        client, "p1-repair@example.com"
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        "not-json {broken",
        {"action": "assign"},
        {"action": "finalize", "summary": "repaired and finished"},
    )
    orchestrator = _orchestrator(router, FakeGateway())
    summary = await orchestrator.run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.final_summary == "repaired and finished"

    requests = router.requests_for("STRATEGIST")
    assert len(requests) == 3
    assert len(requests[0].messages) == 1
    repair_messages = requests[1].messages
    assert [m.role for m in repair_messages] == ["system", "assistant", "user"]
    assert repair_messages[1].content == "not-json {broken"
    assert "校验错误" in repair_messages[2].content
    assert "task" in repair_messages[2].content
    assert requests[2].messages[-1].role == "user"


async def test_repair_retries_exhausted_fails_with_invalid_agent_output(
    client: AsyncClient, db_session: Any
) -> None:
    _token, _ws, engagement_id = await _create_engagement(
        client, "p1-repair-exhausted@example.com"
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        "still not json",
        '{"action":"unknown","task":"x"}',
        '{"action":"assign"}',
    )
    orchestrator = _orchestrator(router, FakeGateway())
    summary = await orchestrator.run_engagement(engagement_id)
    assert summary.status == "FAILED"
    assert summary.terminal_reason == "INVALID_AGENT_OUTPUT"
    assert len(router.requests_for("STRATEGIST")) == 3
    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        assert engagement.status is EngagementStatus.FAILED
        assert engagement.terminal_reason == "INVALID_AGENT_OUTPUT"


async def test_llm_audit_persists_prompt_role_and_version(
    client: AsyncClient, db_session: Any
) -> None:
    _token, ws_id, _eid = await _create_engagement(client, "p1-prompt-audit@example.com")
    workspace_id = uuid.UUID(ws_id)
    endpoint_id = uuid.uuid4()
    db_session.add(
        LlmEndpoint(
            id=endpoint_id,
            workspace_id=workspace_id,
            name="audit-endpoint",
            provider=LlmProvider.OPENAI_COMPAT,
            tier=LlmTier.TIER_1_REASONING,
            base_url="https://llm.test/v1",
            model_name="model-x",
            weight=100,
        )
    )
    await db_session.commit()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        router = ModelRouter(
            session_factory=get_sessionmaker(),
            http_client=mock_client,
        )
        response = await router.complete(
            LLMRequest(
                tier=LlmTier.TIER_1_REASONING.value,
                role="STRATEGIST",
                messages=[ChatMessage(role="system", content="sys")],
                workspace_id=workspace_id,
                metadata={"prompt_role": "strategist", "prompt_version": "v5"},
            )
        )
        assert response.content == "ok"
        await router.aclose()

    logs = (
        (
            await db_session.execute(
                select(LlmInvocationLog).where(
                    LlmInvocationLog.workspace_id == workspace_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(logs) == 1
    summary = logs[0].redacted_summary or {}
    assert summary["prompt_role"] == "strategist"
    assert summary["prompt_version"] == "v5"


async def test_auth_context_headers_are_merged_and_explicit_wins(
    client: AsyncClient, db_session: Any
) -> None:
    _token, _ws, engagement_id = await _create_engagement(
        client, "p1-auth-context@example.com"
    )
    snapshot = CheckpointStateSnapshot(
        active_goals=["Probe with injected auth"],
        working_memory_summary="seeded auth context",
        auth_context={
            "Authorization": "Bearer injected-token",
            "X-User-Id": "10086",
        },
    )
    db_session.add(
        CheckpointNode(
            engagement_id=engagement_id,
            parent_id=None,
            branch_name="main",
            node_type=CheckpointNodeType.PLAN,
            state_snapshot=snapshot.model_dump(mode="json"),
            payload={"root": True},
        )
    )
    await db_session.commit()
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Fetch profile", "goal": "verify auth merge"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {
                "method": "GET",
                "url": "https://target.example/profile",
                "headers": {"Authorization": "Bearer explicit-token"},
            },
        },
    )
    router.set_default("VERIFIER", {"confirmed": False, "confidence": 0.1})
    gateway = FakeGateway()
    summary = await _orchestrator(router, gateway).run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    headers = gateway.replay_calls[0]["headers"]
    assert headers["Authorization"] == "Bearer explicit-token"
    assert headers["X-User-Id"] == "10086"

    async with get_sessionmaker()() as session:
        node = await session.scalar(
            select(CheckpointNode)
            .where(
                CheckpointNode.engagement_id == engagement_id,
                CheckpointNode.node_type == CheckpointNodeType.TOOL_CALL,
            )
            .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
            .limit(1)
        )
    assert node is not None
    assert node.payload["arguments"]["headers"]["X-User-Id"] == "10086"


async def test_session_cookies_and_tokens_persist_and_display_is_redacted(
    client: AsyncClient,
) -> None:
    token, _ws, engagement_id = await _create_engagement(
        client, "p1-session@example.com"
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Login", "goal": "obtain session"},
        {"action": "assign", "task": "Read profile", "goal": "reuse session"},
        {"action": "finalize", "summary": "session flow done"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/signin"},
        },
        {
            "tool": "replay_http",
            "arguments": {
                "method": "GET",
                "url": "https://target.example/profile",
                "headers": {"X-Trace": "profile"},
            },
        },
    )
    router.push("VERIFIER", {"confirmed": False, "confidence": 0.1})
    gateway = FakeGateway()

    async def responder(**call: Any) -> ReplayOutcome:
        if call["url"].endswith("/signin"):
            return ReplayOutcome(
                status_code=200,
                headers={
                    "Set-Cookie": "sid=abc123; Path=/; HttpOnly; SameSite=Lax",
                    "X-Auth-Token": "header-token",
                },
                body='{"data":{"access_token":"jwt-login-xyz"}}',
                url=call["url"],
                method="GET",
            )
        return ReplayOutcome(
            status_code=404,
            headers={},
            body="not found",
            url=call["url"],
            method="GET",
        )

    gateway.replay_responder = responder
    summary = await _orchestrator(router, gateway).run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    assert len(gateway.replay_calls) == 2
    second_headers = gateway.replay_calls[1]["headers"]
    assert second_headers["Cookie"] == "sid=abc123"
    assert second_headers["Authorization"] == "Bearer jwt-login-xyz"
    assert second_headers["X-Auth-Token"] == "header-token"
    assert second_headers["X-Trace"] == "profile"

    async with get_sessionmaker()() as session:
        latest = await session.scalar(
            select(CheckpointNode)
            .where(CheckpointNode.engagement_id == engagement_id)
            .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
            .limit(1)
        )
        assert latest is not None
        stored = CheckpointStateSnapshot.model_validate(latest.state_snapshot)
        assert stored.session_state.cookies["https://target.example"]["sid"] == "abc123"
        assert (
            stored.session_state.auth_headers["https://target.example"]["Authorization"]
            == "Bearer jwt-login-xyz"
        )
        event_data = checkpoint_event_data(latest)
    event_text = json.dumps(event_data, ensure_ascii=False)
    for secret in ("abc123", "jwt-login-xyz", "header-token"):
        assert secret not in event_text

    listed = await client.get(
        f"/api/v1/engagements/{engagement_id}/checkpoints", headers=bearer(token)
    )
    assert listed.status_code == 200, listed.text
    listed_text = listed.text
    for secret in ("abc123", "jwt-login-xyz", "header-token"):
        assert secret not in listed_text
    assert "[REDACTED]" in listed_text
