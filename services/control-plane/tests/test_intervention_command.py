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
    engagement.status = EngagementStatus.COMPLETED
    await db_session.commit()
    terminal = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": "任务已结束"},
        headers=bearer(token),
    )
    assert terminal.status_code == 409
    assert problem(terminal)["detail"] == "任务已结束，无法发送指挥指令"
