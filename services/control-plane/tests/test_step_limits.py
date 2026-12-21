"""Default/unlimited max_steps and per-run step accounting on resume."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CheckpointNodeType, EngagementStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import ReplayOutcome
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


def _orchestrator(router: Any, gateway: Any, **config_kwargs: Any) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(**config_kwargs),
    )


async def _setup(
    client: AsyncClient, *, email: str, safety_policy: dict[str, Any] | None = None
) -> uuid.UUID:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Steps WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "步数测试任务",
            "description": "https://target.example",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": safety_policy or {},
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["data"]["id"])


def _probe_router(urls: list[str]) -> ScriptedRouter:
    router = ScriptedRouter(usage_tokens=5)
    strategist: list[dict[str, Any]] = [
        {"action": "assign", "task": f"probe {url}", "goal": "explore"} for url in urls
    ]
    strategist.append({"action": "finalize", "summary": "done"})
    router.push("STRATEGIST", *strategist)
    router.push(
        "OPERATOR",
        *[
            {
                "tool": "replay_http",
                "arguments": {"method": "GET", "url": url},
                "rationale": "probe",
            }
            for url in urls
        ],
    )
    return router


async def _not_found_gateway() -> FakeGateway:
    gateway = FakeGateway()

    async def responder(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = responder
    return gateway


async def test_defaults_are_unlimited_and_zero_overrides_config(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    defaults = OrchestratorConfig()
    assert defaults.max_steps == 0
    assert defaults.max_tokens == 0
    assert defaults.max_concurrency == 3
    url = "http://127.0.0.1:8000"
    token, _ = await register(client, "steps-zero@example.com")
    workspace = await create_workspace(client, token, "Steps API WS")
    created = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "不限步数",
            "description": "https://target.example",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": {"max_steps": 0, "token_budget": 0},
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    engagement_id = uuid.UUID(created.json()["data"]["id"])

    invalid = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "非法步数",
            "description": "https://target.example",
            "operation_mode": "READ_ONLY",
            "safety_policy": {"max_steps": -1},
        },
        headers=bearer(token),
    )
    assert invalid.status_code == 422

    invalid_concurrency = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "非法并发",
            "description": "https://target.example",
            "operation_mode": "READ_ONLY",
            "safety_policy": {"max_concurrency": 6},
        },
        headers=bearer(token),
    )
    assert invalid_concurrency.status_code == 422

    router = _probe_router([f"{url}/p1", f"{url}/p2", f"{url}/p3"])
    gateway = await _not_found_gateway()
    # Tiny config defaults must be ignored when both limits are explicitly 0.
    orchestrator = _orchestrator(router, gateway, max_steps=2, max_tokens=10)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason is None
    assert summary.steps_executed == 3
    assert len(gateway.replay_calls) == 3
    nodes = (
        (
            await db_session.execute(
                select(CheckpointNode).where(
                    CheckpointNode.engagement_id == engagement_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert not any((node.payload or {}).get("wrapup") is True for node in nodes)


async def test_resume_counts_only_new_steps_since_resume(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client,
        email="steps-resume-count@example.com",
        safety_policy={"max_steps": 2},
    )
    seed = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={
            "active_goals": ["https://target.example"],
            "working_memory_summary": "historical progress",
            "step_count": 50,
        },
        payload={"root": True},
    )
    db_session.add(seed)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.PAUSED
    await db_session.commit()

    url = "http://127.0.0.1:8000"
    router = _probe_router([f"{url}/p1", f"{url}/p2"])
    gateway = await _not_found_gateway()
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.terminal_reason == "MAX_STEPS_EXCEEDED"
    assert summary.steps_executed == 2
    assert len(gateway.replay_calls) == 2
    nodes = (
        (
            await db_session.execute(
                select(CheckpointNode)
                .where(CheckpointNode.engagement_id == engagement_id)
                .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
            )
        )
        .scalars()
        .all()
    )
    wrapup = nodes[-1]
    assert wrapup.node_type is CheckpointNodeType.COMPACTION
    payload = wrapup.payload or {}
    assert payload["wrapup"] is True
    assert payload["reason"] == "MAX_STEPS_EXCEEDED"
    assert payload["run_steps"] == 2
    assert payload["step_count"] == 52
    assert "after 2 steps" in wrapup.state_snapshot["working_memory_summary"]
    assert "after 52 steps" not in wrapup.state_snapshot["working_memory_summary"]


async def test_resume_does_not_count_historical_steps_against_limit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client,
        email="steps-resume-pass@example.com",
        safety_policy={"max_steps": 100},
    )
    seed = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={
            "active_goals": ["https://target.example"],
            "working_memory_summary": "historical progress",
            "step_count": 99,
        },
        payload={"root": True},
    )
    db_session.add(seed)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.PAUSED
    await db_session.commit()

    url = "http://127.0.0.1:8000"
    router = _probe_router([f"{url}/p1", f"{url}/p2"])
    gateway = await _not_found_gateway()
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason is None
    assert len(gateway.replay_calls) == 2
    nodes = (
        (
            await db_session.execute(
                select(CheckpointNode).where(
                    CheckpointNode.engagement_id == engagement_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert not any((node.payload or {}).get("reason") == "MAX_STEPS_EXCEEDED" for node in nodes)
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED
