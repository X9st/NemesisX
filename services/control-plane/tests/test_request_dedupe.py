"""Engagement-wide request dedupe, cancel cleanup and wake semantics tests."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.enums import (
    CheckpointNodeType,
    EngagementStatus,
    ExplorationBranchSource,
    ExplorationBranchStatus,
)
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.domain.models.request_fingerprint import EngagementRequestFingerprint
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import ReplayOutcome
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_workspace, problem, register


def _orchestrator(router: Any, gateway: Any, **config_kwargs: Any) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(**config_kwargs),
    )


async def _setup_engagement(
    client: AsyncClient, email: str, *, safety_policy: dict[str, Any] | None = None
) -> tuple[str, uuid.UUID]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Dedupe WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "去重与清理测试",
            "description": "https://target.example",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": safety_policy or {},
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, uuid.UUID(response.json()["data"]["id"])


def _dispatch(action: str, **extra: Any) -> dict[str, Any]:
    return {"action": action, **extra}


async def test_cross_branch_dedupe_blocks_siblings_but_allows_auth_diff(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _token, engagement_id = await _setup_engagement(
        client, "dedupe-cross@example.com", safety_policy={"max_concurrency": 1}
    )
    target_url = "https://target.example/data"
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        _dispatch(
            "dispatch",
            summary="拆分为三个方向",
            branches=[
                {"title": "订单数据处理", "objective": "处理订单数据"},
                {"title": "用户资料核查", "objective": "核查用户资料"},
                {"title": "支付配置检查", "objective": "检查支付配置"},
            ],
        ),
        _dispatch("assign", task="Fetch data", goal="orders"),
        _dispatch("finalize", summary="orders done"),
        _dispatch("assign", task="Fetch data again", goal="users"),
        _dispatch("finalize", summary="users done"),
        _dispatch("assign", task="Fetch data with cookie", goal="pay"),
        _dispatch("finalize", summary="pay done"),
        _dispatch("finalize", summary="复盘收敛：并发方向已覆盖，无新增高价值方向。"),
    )
    base_args = {"method": "GET", "url": target_url}
    router.push(
        "OPERATOR",
        {"tool": "replay_http", "arguments": base_args, "rationale": "orders"},
        {"tool": "replay_http", "arguments": base_args, "rationale": "users"},
        {
            "tool": "replay_http",
            "arguments": {**base_args, "headers": {"Cookie": "sid=user-a"}},
            "rationale": "pay with auth",
        },
    )
    gateway = FakeGateway()

    async def not_found(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = not_found
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert len(gateway.replay_calls) == 2
    assert gateway.replay_calls[0]["url"] == target_url
    assert gateway.replay_calls[1]["headers"] == {"Cookie": "sid=user-a"}
    rows = await db_session.execute(
        select(EngagementRequestFingerprint).where(
            EngagementRequestFingerprint.engagement_id == engagement_id
        )
    )
    assert len(list(rows.scalars().all())) == 2

    branch_rows = (
        (
            await db_session.execute(
                select(ExplorationBranch)
                .where(ExplorationBranch.engagement_id == engagement_id)
                .order_by(ExplorationBranch.priority.asc())
            )
        )
        .scalars()
        .all()
    )
    assert len(branch_rows) == 3
    duplicate_branch = branch_rows[1].branch_name
    tool_nodes = (
        (
            await db_session.execute(
                select(CheckpointNode).where(
                    CheckpointNode.engagement_id == engagement_id,
                    CheckpointNode.node_type == CheckpointNodeType.TOOL_CALL,
                )
            )
        )
        .scalars()
        .all()
    )
    by_branch = {node.branch_name: node for node in tool_nodes}
    duplicate_result = (by_branch[duplicate_branch].payload or {})["result"]
    assert duplicate_result["duplicate"] is True
    assert "该请求已执行过" in duplicate_result["error"]
    assert "已由分支" in duplicate_result["error"]
    assert "线索" in duplicate_result["error"]


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=5)
    engine = make_test_engine(router, FakeGateway())
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine, router=router)


async def _seed_branch(
    db_session: AsyncSession,
    engagement_id: uuid.UUID,
    branch_name: str,
    *,
    title: str,
    status: ExplorationBranchStatus = ExplorationBranchStatus.PENDING,
    source: ExplorationBranchSource = ExplorationBranchSource.AUTO,
) -> ExplorationBranch:
    row = ExplorationBranch(
        engagement_id=engagement_id,
        branch_name=branch_name,
        title=title,
        objective=title,
        source=source,
        status=status,
        priority=10,
    )
    db_session.add(row)
    await db_session.commit()
    return row


async def test_cancel_marks_pending_branches_cancelled(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, engagement_id = await _setup_engagement(client, "cancel-pending@example.com")
    await _seed_branch(db_session, engagement_id, "auto-p1", title="待执行方向一")
    await _seed_branch(db_session, engagement_id, "auto-p2", title="待执行方向二")

    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/control",
        json={"action": "cancel"},
        headers=bearer(token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "CANCELLED"
    rows = (
        (
            await db_session.execute(
                select(ExplorationBranch).where(
                    ExplorationBranch.engagement_id == engagement_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert all(row.status is ExplorationBranchStatus.CANCELLED for row in rows)
    assert all("待执行分支已清理" in (row.summary or "") for row in rows)


async def test_wake_with_instruction_does_not_revive_old_pending_queue(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, engagement_id = await _setup_engagement(client, "wake-no-revive@example.com")
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.status = EngagementStatus.CANCELLED
    engagement.terminal_reason = "USER_CANCELLED"
    root = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={
            "active_goals": ["https://target.example"],
            "working_memory_summary": "history",
            "step_count": 0,
        },
        payload={"root": True},
    )
    db_session.add(root)
    await db_session.commit()
    await _seed_branch(db_session, engagement_id, "auto-old-1", title="历史旧方向一")
    await _seed_branch(db_session, engagement_id, "auto-old-2", title="历史旧方向二")

    api.router.push(
        "STRATEGIST",
        _dispatch(
            "finalize",
            summary="仅执行新指令分支后结束",
            blocked_reason="当前仅需按新指令复核，无可用额外工具",
        ),
    )
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/interventions",
        json={"instruction": "仅复核登录接口的未授权访问"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["node_type"] == "HUMAN_INTERVENTION"
    assert data["branch_name"].startswith("cmd-")

    fetched = response
    for _ in range(100):
        fetched = await client.get(
            f"/api/v1/engagements/{engagement_id}", headers=bearer(token)
        )
        if fetched.json()["data"]["status"] == "COMPLETED":
            break
        await asyncio.sleep(0.05)
    assert fetched.json()["data"]["status"] == "COMPLETED"

    old_rows = (
        (
            await db_session.execute(
                select(ExplorationBranch).where(
                    ExplorationBranch.engagement_id == engagement_id,
                    ExplorationBranch.branch_name.in_(["auto-old-1", "auto-old-2"]),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(old_rows) == 2
    assert all(row.status is ExplorationBranchStatus.CANCELLED for row in old_rows)
    assert all("人工指令唤醒" in (row.summary or "") for row in old_rows)
    old_checkpoints = await db_session.scalar(
        select(func.count())
        .select_from(CheckpointNode)
        .where(
            CheckpointNode.engagement_id == engagement_id,
            CheckpointNode.branch_name.in_(["auto-old-1", "auto-old-2"]),
        )
    )
    assert old_checkpoints == 0
    assert len(api.router.requests_for("STRATEGIST")) == 1


async def test_skip_pending_branch_endpoint(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, engagement_id = await _setup_engagement(client, "skip-branch@example.com")
    await _seed_branch(db_session, engagement_id, "auto-skip", title="待跳过方向")
    await _seed_branch(
        db_session,
        engagement_id,
        "auto-running",
        title="运行中方向",
        status=ExplorationBranchStatus.RUNNING,
    )
    skipped = await client.post(
        f"/api/v1/engagements/{engagement_id}/branches/auto-skip/skip",
        headers=bearer(token),
    )
    assert skipped.status_code == 200, skipped.text
    body = skipped.json()["data"]
    assert body["status"] == "CANCELLED"
    assert body["summary"] == "用户已跳过该探索方向"
    again = await client.post(
        f"/api/v1/engagements/{engagement_id}/branches/auto-skip/skip",
        headers=bearer(token),
    )
    assert again.status_code == 409
    running = await client.post(
        f"/api/v1/engagements/{engagement_id}/branches/auto-running/skip",
        headers=bearer(token),
    )
    assert running.status_code == 409
    missing = await client.post(
        f"/api/v1/engagements/{engagement_id}/branches/auto-missing/skip",
        headers=bearer(token),
    )
    assert missing.status_code == 404
    assert problem(missing)["code"] == "not_found"
