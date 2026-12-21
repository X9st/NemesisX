"""Workbench command input: draft start and active-branch intervention tests."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.domain.enums import CheckpointNodeType, EngagementStatus
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.engine.state import RESUME_SYSTEM_NOTICE
from app.events import EVENT_CHECKPOINT_CREATED, EVENT_ENGAGEMENT_STATUS, InMemoryEventBus
from app.infra.runner_hub import RunnerSessionHub
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_user_and_join, create_workspace, problem, register


@pytest_asyncio.fixture()
async def command_engine(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=5)
    engine = make_test_engine(router, FakeGateway(), hub=RunnerSessionHub())
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine, router=router)


async def _setup(
    client: AsyncClient, *, email: str = "cmd-owner@example.com"
) -> tuple[str, dict[str, Any], str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Command WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "指挥测试任务", "description": "https://target.example 授权范围"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace, str(response.json()["data"]["id"])


async def test_draft_command_starts_task_with_human_intervention(
    command_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = command_engine.client
    bus: InMemoryEventBus = command_engine.engine.events
    token, workspace, eid = await _setup(client)
    command_engine.router.push(
        "STRATEGIST", {"action": "finalize", "summary": "指令已执行"}
    )

    response = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": "重点检查订单接口的越权访问"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["node_type"] == "HUMAN_INTERVENTION"
    assert data["branch_name"] == "main"
    assert data["parent_id"] is None
    assert data["payload"]["instruction_override"] == "重点检查订单接口的越权访问"
    assert "重点检查订单接口的越权访问" in data["state_snapshot"]["working_memory_summary"]

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        statuses = [
            event.data.get("status")
            for event in bus.buffered(eid)
            if event.type == EVENT_ENGAGEMENT_STATUS
        ]
        if "COMPLETED" in statuses:
            break
        await asyncio.sleep(0.05)
    events = bus.buffered(eid)
    statuses = [
        event.data["status"] for event in events if event.type == EVENT_ENGAGEMENT_STATUS
    ]
    assert statuses[0] == "RUNNING"
    assert "COMPLETED" in statuses
    created = [event.data for event in events if event.type == EVENT_CHECKPOINT_CREATED]
    assert created[0]["node_type"] == "HUMAN_INTERVENTION"
    assert created[0]["payload"]["instruction_override"] == "重点检查订单接口的越权访问"

    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.workspace_id == uuid.UUID(workspace["id"]),
            AuditLog.action == "engagement.intervention.submitted",
            AuditLog.resource_id == eid,
        )
    )
    assert audit is not None
    assert audit.after_snapshot is not None
    assert audit.after_snapshot["started_from_draft"] is True


async def test_active_command_forks_from_latest_branch_checkpoint(
    command_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = command_engine.client
    bus: InMemoryEventBus = command_engine.engine.events
    token, workspace, eid = await _setup(client, email="cmd-active@example.com")
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.PAUSED
    await db_session.commit()
    root = CheckpointNode(
        engagement_id=engagement.id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={"active_goals": ["枚举订单接口"], "working_memory_summary": "root"},
        payload={"root": True},
    )
    db_session.add(root)
    await db_session.commit()
    command_engine.router.push(
        "STRATEGIST", {"action": "finalize", "summary": "切换策略后结束"}
    )

    response = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": "尝试大小写绕过 WAF", "branch_name": "main"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["node_type"] == "HUMAN_INTERVENTION"
    assert data["branch_name"].startswith("cmd-")
    assert data["parent_id"] == str(root.id)
    assert data["branch_name"] != "main"
    assert data["payload"]["instruction_override"] == "尝试大小写绕过 WAF"
    assert "尝试大小写绕过 WAF" in data["state_snapshot"]["working_memory_summary"]
    branch_row = await db_session.scalar(
        select(ExplorationBranch).where(
            ExplorationBranch.engagement_id == uuid.UUID(eid),
            ExplorationBranch.branch_name == data["branch_name"],
        )
    )
    assert branch_row is not None
    assert branch_row.title == "尝试大小写绕过 WAF"
    assert branch_row.source.value == "HUMAN"

    events = bus.buffered(eid)
    assert any(
        event.type == EVENT_CHECKPOINT_CREATED and event.data["id"] == data["id"]
        for event in events
    )
    statuses = [
        event.data["status"] for event in events if event.type == EVENT_ENGAGEMENT_STATUS
    ]
    assert "RUNNING" in statuses

    auditor, _ = await create_user_and_join(
        client, token, workspace["id"], "cmd-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": "auditor should fail"},
        headers=bearer(auditor),
    )
    assert denied.status_code == 403

    blank = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": "   "},
        headers=bearer(token),
    )
    assert blank.status_code == 422
    assert problem(blank)["code"] == "unprocessable"

    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.ARCHIVED
    await db_session.commit()
    terminal = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": "任务已归档"},
        headers=bearer(token),
    )
    assert terminal.status_code == 409
    assert problem(terminal)["detail"] == "任务已归档，无法发送指挥指令"


async def test_completed_command_wakes_task_and_cleans_budget_memory(
    command_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = command_engine.client
    bus: InMemoryEventBus = command_engine.engine.events
    token, _workspace, eid = await _setup(client, email="cmd-completed@example.com")
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.COMPLETED
    engagement.terminal_reason = "TOKEN_BUDGET_EXCEEDED"
    engagement.safety_policy = {"token_budget": 0}
    await db_session.commit()
    stale = (
        "Wrap-up (TOKEN_BUDGET_EXCEEDED) after 6 steps. Remaining goals: "
        "https://target.example. Engagement 指挥测试任务 initialized\n"
        "原因：会话 token 预算耗尽（TOKEN_BUDGET_EXCEEDED）。"
    )
    wrap = CheckpointNode(
        engagement_id=engagement.id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.COMPACTION,
        state_snapshot={
            "active_goals": ["https://target.example"],
            "working_memory_summary": stale,
            "step_count": 6,
        },
        payload={"wrapup": True, "reason": "TOKEN_BUDGET_EXCEEDED", "step_count": 6},
    )
    db_session.add(wrap)
    await db_session.commit()

    instruction = "继续深入挖掘 /zcy-admin 和前端 JS 接口"
    command_engine.router.push(
        "STRATEGIST",
        {
            "action": "finalize",
            "summary": "未自检的过早总结",
            "blocked_reason": "当前无可用工具",
        },
        {
            "action": "finalize",
            "summary": "覆盖 JS 与 API 后结束",
            "blocked_reason": "当前无可用工具",
        },
    )
    response = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": instruction, "branch_name": "main"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["node_type"] == "HUMAN_INTERVENTION"
    assert data["branch_name"].startswith("cmd-")
    assert data["parent_id"] == str(wrap.id)
    memory = data["state_snapshot"]["working_memory_summary"]
    assert instruction in memory
    assert RESUME_SYSTEM_NOTICE in memory
    assert "Wrap-up (TOKEN_BUDGET_EXCEEDED)" not in memory
    assert "TOKEN_BUDGET_EXCEEDED" not in memory

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        statuses = [
            event.data.get("status")
            for event in bus.buffered(eid)
            if event.type == EVENT_ENGAGEMENT_STATUS
        ]
        if "COMPLETED" in statuses:
            break
        await asyncio.sleep(0.05)
    statuses = [
        event.data["status"]
        for event in bus.buffered(eid)
        if event.type == EVENT_ENGAGEMENT_STATUS
    ]
    assert statuses[0] == "RUNNING"
    assert "COMPLETED" in statuses
    # The first premature finalize was rejected by the self-check guard.
    assert len(command_engine.router.requests_for("STRATEGIST")) == 2

    audit = await db_session.scalar(
        select(AuditLog)
        .where(
            AuditLog.resource_id == eid,
            AuditLog.action == "engagement.intervention.submitted",
        )
        .order_by(AuditLog.created_at.desc())
    )
    assert audit is not None
    assert audit.after_snapshot is not None
    assert audit.after_snapshot["previous_status"] == "COMPLETED"
