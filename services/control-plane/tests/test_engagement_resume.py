"""Retry/continue support for FAILED, PAUSED and CANCELLED engagements."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.enums import CheckpointNodeType, EngagementStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.state import RESUME_SYSTEM_NOTICE
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_workspace, register


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=5)
    gateway = FakeGateway()
    engine = make_test_engine(router, gateway)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine, router=router, gateway=gateway)


async def _setup(client: AsyncClient, email: str) -> tuple[str, str, uuid.UUID]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Resume WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "Resume Engagement",
            "description": "Test https://shop.example.com",
            "operation_mode": "ACTIVE_VERIFY",
            "skill_ids": [],
            "mcp_server_ids": [],
            "custom_tool_ids": [],
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], uuid.UUID(response.json()["data"]["id"])


async def _seed_checkpoint(
    db_session: AsyncSession, engagement_id: uuid.UUID
) -> CheckpointNode:
    node = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.TOOL_CALL,
        state_snapshot={"active_goals": ["g"], "working_memory_summary": "kept history"},
        payload={"tool": "replay_http", "arguments": {"method": "GET", "url": "https://shop.example.com/"}},
    )
    db_session.add(node)
    await db_session.commit()
    return node


@pytest.mark.parametrize(
    "status", [EngagementStatus.FAILED, EngagementStatus.PAUSED, EngagementStatus.CANCELLED]
)
async def test_control_resume_from_failed_paused_cancelled(
    api: SimpleNamespace,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    status: EngagementStatus,
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, f"resume-{status.value.lower()}@example.com")
    checkpoint = await _seed_checkpoint(db_session, engagement_id)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = status
    engagement.terminal_reason = (
        "INVALID_AGENT_OUTPUT" if status is EngagementStatus.FAILED else None
    )
    await db_session.commit()

    started: list[uuid.UUID] = []
    monkeypatch.setattr(
        api.engine, "start_engagement", lambda eid: started.append(eid) or None
    )
    action = "start" if status is EngagementStatus.FAILED else "resume"
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": action},
        headers=bearer(token),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "RUNNING"
    assert data["terminal_reason"] is None
    assert started == [engagement_id]

    # History is preserved: the previous checkpoint is still the latest one.
    async with AsyncSession(bind=db_session.bind) as fresh:
        nodes = (
            (
                await fresh.execute(
                    select(CheckpointNode).where(
                        CheckpointNode.engagement_id == engagement_id
                    )
                )
            )
            .scalars()
            .all()
        )
    assert [node.id for node in nodes] == [checkpoint.id]


async def test_control_resume_runs_from_latest_checkpoint_and_completes(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, "resume-flow@example.com")
    await _seed_checkpoint(db_session, engagement_id)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.FAILED
    engagement.terminal_reason = "INVALID_AGENT_OUTPUT"
    await db_session.commit()

    api.router.push("STRATEGIST", {"action": "finalize", "summary": "resumed and finished"})
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": "resume"},
        headers=bearer(token),
    )
    assert response.status_code == 200, response.text

    import asyncio

    for _ in range(100):
        fetched = await client.get(
            f"/api/v1/engagements/{engagement_id}", headers=bearer(token)
        )
        if fetched.json()["data"]["status"] == "COMPLETED":
            break
        await asyncio.sleep(0.05)
    assert fetched.json()["data"]["status"] == "COMPLETED"
    assert fetched.json()["data"]["terminal_reason"] is None

    async with AsyncSession(bind=db_session.bind) as fresh:
        nodes = (
            (
                await fresh.execute(
                    select(CheckpointNode)
                    .where(CheckpointNode.engagement_id == engagement_id)
                    .order_by(CheckpointNode.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
    assert len(nodes) >= 2  # previous history plus the new finalized plan node


async def test_intervention_retry_from_failed_with_new_instruction(
    api: SimpleNamespace,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, "resume-cmd@example.com")
    previous = await _seed_checkpoint(db_session, engagement_id)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.FAILED
    engagement.terminal_reason = "INVALID_AGENT_OUTPUT"
    await db_session.commit()

    branches: list[dict[str, Any]] = []
    monkeypatch.setattr(
        api.engine,
        "start_branch",
        lambda eid, **kwargs: branches.append({"engagement_id": eid, **kwargs}) or None,
    )
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/interventions",
        json={"instruction": "换用更稳妥的只读探测继续", "branch_name": "main"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    node = response.json()["data"]
    assert node["node_type"] == "HUMAN_INTERVENTION"
    assert node["parent_id"] == str(previous.id)
    assert node["branch_name"].startswith("cmd-")
    assert branches and branches[0]["instruction_override"] == "换用更稳妥的只读探测继续"
    assert str(branches[0]["start_checkpoint_id"]) == node["id"]

    fetched = await client.get(f"/api/v1/engagements/{engagement_id}", headers=bearer(token))
    assert fetched.json()["data"]["status"] == "RUNNING"
    assert fetched.json()["data"]["terminal_reason"] is None


async def test_resume_budget_exhausted_with_unlimited_budget(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, "resume-budget@example.com")
    await _seed_checkpoint(db_session, engagement_id)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.COMPLETED
    engagement.terminal_reason = "TOKEN_BUDGET_EXCEEDED"
    engagement.safety_policy = {"max_tokens": 15, "max_steps": 20}
    await db_session.commit()

    api.router.push(
        "STRATEGIST", {"action": "finalize", "summary": "resumed with unlimited budget"}
    )
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": "resume", "token_budget": 0},
        headers=bearer(token),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "RUNNING"
    assert data["safety_policy"]["token_budget"] == 0
    assert "max_tokens" not in data["safety_policy"]

    fetched = response
    for _ in range(100):
        fetched = await client.get(
            f"/api/v1/engagements/{engagement_id}", headers=bearer(token)
        )
        if fetched.json()["data"]["status"] == "COMPLETED":
            break
        await asyncio.sleep(0.05)
    assert fetched.json()["data"]["status"] == "COMPLETED"
    assert fetched.json()["data"]["terminal_reason"] is None


async def test_budget_exhausted_alias_can_resume(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, "resume-budget-alias@example.com")
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.COMPLETED
    engagement.terminal_reason = "TOKEN_BUDGET_EXHAUSTED"
    await db_session.commit()

    started: list[uuid.UUID] = []
    api.engine.start_engagement = lambda eid: started.append(eid) or None  # type: ignore[method-assign]
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": "resume", "token_budget": 0},
        headers=bearer(token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "RUNNING"
    assert started == [engagement_id]


async def test_token_budget_zero_accepted_and_negative_rejected(
    api: SimpleNamespace,
) -> None:
    client: AsyncClient = api.client
    token, workspace_id, _existing = await _setup(client, "budget-validation@example.com")
    ok = await client.post(
        f"/api/v1/workspaces/{workspace_id}/engagements",
        json={
            "name": "Unlimited budget",
            "description": "https://shop.example.com",
            "operation_mode": "READ_ONLY",
            "safety_policy": {"max_steps": 5, "token_budget": 0},
        },
        headers=bearer(token),
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["data"]["safety_policy"]["token_budget"] == 0

    for field in ("token_budget", "max_tokens"):
        bad = await client.post(
            f"/api/v1/workspaces/{workspace_id}/engagements",
            json={
                "name": "Negative budget",
                "description": "https://shop.example.com",
                "operation_mode": "READ_ONLY",
                "safety_policy": {"max_steps": 5, field: -1},
            },
            headers=bearer(token),
        )
        assert bad.status_code == 422, bad.text


async def test_token_budget_hot_update_while_running_keeps_other_policy_locked(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, "budget-hot@example.com")
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.RUNNING
    engagement.safety_policy = {"max_steps": 10, "max_tokens": 500}
    await db_session.commit()

    lifted = await client.patch(
        f"/api/v1/engagements/{engagement_id}",
        json={"safety_policy": {"max_steps": 10, "token_budget": 0}},
        headers=bearer(token),
    )
    assert lifted.status_code == 200, lifted.text
    assert lifted.json()["data"]["safety_policy"]["token_budget"] == 0

    locked = await client.patch(
        f"/api/v1/engagements/{engagement_id}",
        json={"safety_policy": {"max_steps": 30, "token_budget": 0}},
        headers=bearer(token),
    )
    assert locked.status_code == 409

    negative = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": "resume", "token_budget": -5},
        headers=bearer(token),
    )
    assert negative.status_code == 422, negative.text


async def test_completed_engagement_cannot_retry(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, "resume-completed@example.com")
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.COMPLETED
    await db_session.commit()

    started: list[uuid.UUID] = []
    api.engine.start_engagement = lambda eid: started.append(eid) or None  # type: ignore[method-assign]
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": "resume"},
        headers=bearer(token),
    )
    assert response.status_code == 409
    assert started == []

    engagement.status = EngagementStatus.ARCHIVED
    await db_session.commit()
    intervention = await client.post(
        f"/api/v1/engagements/{engagement_id}/interventions",
        json={"instruction": "继续"},
        headers=bearer(token),
    )
    assert intervention.status_code == 409


async def test_resume_cleans_budget_exhausted_memory_and_appends_notice(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, _ws, engagement_id = await _setup(client, "resume-memory@example.com")
    stale = (
        "Wrap-up (TOKEN_BUDGET_EXCEEDED) after 6 steps. Remaining goals: "
        "https://shop.example.com. Engagement 漏洞挖掘 initialized\n"
        "原因：会话 token 预算耗尽（TOKEN_BUDGET_EXCEEDED）。"
    )
    wrap = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.COMPACTION,
        state_snapshot={
            "active_goals": ["https://shop.example.com"],
            "working_memory_summary": stale,
            "step_count": 6,
        },
        payload={"wrapup": True, "reason": "TOKEN_BUDGET_EXCEEDED", "step_count": 6},
    )
    db_session.add(wrap)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.COMPLETED
    engagement.terminal_reason = "TOKEN_BUDGET_EXCEEDED"
    engagement.safety_policy = {"max_tokens": 15, "max_steps": 20}
    await db_session.commit()

    api.router.push("STRATEGIST", {"action": "finalize", "summary": "resumed cleanly"})
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": "resume", "token_budget": 0},
        headers=bearer(token),
    )
    assert response.status_code == 200, response.text
    fetched = response
    for _ in range(100):
        fetched = await client.get(
            f"/api/v1/engagements/{engagement_id}", headers=bearer(token)
        )
        if fetched.json()["data"]["status"] == "COMPLETED":
            break
        await asyncio.sleep(0.05)
    assert fetched.json()["data"]["status"] == "COMPLETED"

    strategist = api.router.requests_for("STRATEGIST")
    assert len(strategist) == 1
    prompt = strategist[0].messages[0].content
    assert RESUME_SYSTEM_NOTICE in prompt
    assert "Wrap-up (TOKEN_BUDGET_EXCEEDED)" not in prompt
    assert "TOKEN_BUDGET_EXCEEDED" not in prompt
    assert "Engagement 漏洞挖掘 initialized" in prompt
