"""Branch dispatch guardrails: child isolation, caps, dedupe and stall handling."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    EngagementStatus,
    ExplorationBranchStatus,
)
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.engine.exploration import (
    CHILD_DISPATCH_FORBIDDEN_MESSAGE,
    MAX_BRANCH_MEMORY_CHARS,
    derive_branch_specs,
)
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import ReplayOutcome
from app.engine.state import CheckpointStateSnapshot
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
    client: AsyncClient, email: str, *, safety_policy: dict[str, Any] | None = None
) -> uuid.UUID:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Guard WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "分支护栏任务",
            "description": "https://target.example",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": safety_policy or {},
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["data"]["id"])


async def _branches(
    db_session: AsyncSession, engagement_id: uuid.UUID
) -> list[ExplorationBranch]:
    rows = (
        (
            await db_session.execute(
                select(ExplorationBranch)
                .where(ExplorationBranch.engagement_id == engagement_id)
                .order_by(ExplorationBranch.priority.asc(), ExplorationBranch.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def _nodes(db_session: AsyncSession, engagement_id: uuid.UUID) -> list[CheckpointNode]:
    rows = (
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
    return list(rows)


async def test_child_branch_dispatch_is_rejected_with_feedback_not_finalize(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client, "guard-child-dispatch@example.com", safety_policy={"max_concurrency": 1}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "初始测绘完成",
            "branches": [
                {"title": "前端 JS 路由与接口提取", "objective": "提取接口"},
                {"title": "后台接口与鉴权排查（/zcy-admin）", "objective": "鉴权排查"},
            ],
        },
        {
            "action": "dispatch",
            "summary": "子分支试图继续派发",
            "branches": [{"title": "WebSocket 通道测试", "objective": "测试 WS"}],
        },
        {"action": "finalize", "summary": "分支一完成", "blocked_reason": "需要登录凭证"},
        {"action": "finalize", "summary": "分支二完成", "blocked_reason": "需要登录凭证"},
        {"action": "finalize", "summary": "复盘收敛：两个方向已完成，无新增高价值线索。"},
    )
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == [
        "前端 JS 路由与接口提取",
        "后台接口与鉴权排查（/zcy-admin）",
    ]
    nodes = await _nodes(db_session, engagement_id)
    rejected = [
        node for node in nodes if (node.payload or {}).get("dispatch_rejected") is True
    ]
    assert len(rejected) == 1
    assert rejected[0].branch_name != "main"
    assert (rejected[0].payload or {})["reason"] == "CHILD_BRANCH_DISPATCH_FORBIDDEN"
    assert (rejected[0].payload or {})["feedback"] == CHILD_DISPATCH_FORBIDDEN_MESSAGE
    # The next planner prompt on that branch contains the feedback and tries again.
    prompts = [req.messages[0].content for req in router.requests_for("STRATEGIST")]
    assert CHILD_DISPATCH_FORBIDDEN_MESSAGE in prompts[2]
    assert all(branch.status is ExplorationBranchStatus.COMPLETED for branch in branches)


async def test_max_branches_cap_rejects_overflow_dispatch(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client, "guard-max-branches@example.com", safety_policy={"max_branches": 3}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "尝试派发 5 个方向",
            "branches": [
                {"title": "前端 JS bundle 接口提取", "objective": "JS"},
                {"title": "WebSocket 通道安全测试", "objective": "WS"},
                {"/zcy-admin 后台接口未授权探测": "x", "title": "/zcy-admin 后台接口未授权探测"},
                {"title": "登录接口匿名基线测试", "objective": "login"},
                {"title": "静态资源与 sourcemap 泄露排查", "objective": "static"},
            ],
        },
        {"action": "finalize", "summary": "无法派发则直接结束"},
    )
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert await _branches(db_session, engagement_id) == []
    nodes = await _nodes(db_session, engagement_id)
    rejected = [node for node in nodes if (node.payload or {}).get("dispatch_rejected") is True]
    assert len(rejected) == 1
    feedback = (rejected[0].payload or {})["feedback"]
    assert "max_branches=3" in feedback


async def test_dispatch_semantic_dedupe_keeps_one_per_topic_bucket(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client, "guard-dedupe@example.com", safety_policy={"max_concurrency": 1}
    )
    router = ScriptedRouter(usage_tokens=5)
    titles = [
        "前端 JS bundle 接口提取",
        "异步 chunk 与前端脚本路由提取",
        "WebSocket 通道安全测试",
        "WebSocket /zcy-admin/websocket 握手测试",
        "/zcy-admin 后台接口未授权探测",
        "/zcy-admin 后台鉴权基线排查",
        "登录接口匿名基线测试",
        "静态资源与 sourcemap 泄露排查",
    ]
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "混合重复方向",
            "branches": [
                {"title": title, "objective": f"目标 {title}"} for title in titles
            ],
        },
        *[
            {"action": "finalize", "summary": f"完成：{title}", "blocked_reason": "需要登录凭证"}
            for title in titles
        ],
        {"action": "finalize", "summary": "复盘收敛：已探索方向全部覆盖。"},
    )
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == [
        "前端 JS bundle 接口提取",
        "WebSocket 通道安全测试",
        "/zcy-admin 后台接口未授权探测",
        "登录接口匿名基线测试",
        "静态资源与 sourcemap 泄露排查",
    ]


async def test_child_branch_context_is_isolated_and_compact(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client, "guard-context@example.com", safety_policy={"max_concurrency": 1}
    )
    homepage = (
        '<html><script>window.SITE_CONFIG={"apiURL":"https://target.example/zcy-admin",'
        '"socketURL":"wss://target.example/ws"};</script>'
        '<script src="/assets/app.js"></script>'
        '<form action="/login" method="post"></form></html>'
    )
    gateway = FakeGateway()

    async def responder(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(status_code=200, body=homepage, url=call["url"], method="GET")

    gateway.replay_responder = responder
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Fetch homepage", "goal": "map surface"},
        {"action": "finalize", "summary": "首页探测完成"},
        {
            "action": "dispatch",
            "summary": "按线索拆方向",
            "branches": [
                {"title": "前端 JS 路由与接口提取", "objective": "拉取 app.js 提取接口"},
                {"title": "WebSocket 接口安全测试", "objective": "测试 WebSocket 鉴权"},
            ],
        },
        {"action": "finalize", "summary": "JS 分支完成", "blocked_reason": "需要登录凭证"},
        {"action": "finalize", "summary": "WS 分支完成", "blocked_reason": "需要登录凭证"},
        {"action": "finalize", "summary": "复盘收敛：线索方向已完成。"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/"},
            "rationale": "home",
        },
    )
    router.push("VERIFIER", {"confirmed": False, "confidence": 0.1})
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    branches = await _branches(db_session, engagement_id)
    nodes = await _nodes(db_session, engagement_id)
    root_by_id = {node.id: node for node in nodes}
    snapshots: list[CheckpointStateSnapshot] = []
    for branch in branches:
        assert branch.root_checkpoint_id is not None
        snapshot = CheckpointStateSnapshot.model_validate(
            root_by_id[branch.root_checkpoint_id].state_snapshot
        )
        snapshots.append(snapshot)
        assert len(snapshot.working_memory_summary) <= MAX_BRANCH_MEMORY_CHARS
        assert "目标范围：" in snapshot.working_memory_summary
        assert "[探索方向]" in snapshot.working_memory_summary
        assert "Recent tool observations" not in snapshot.working_memory_summary
    js_snapshot, ws_snapshot = snapshots
    js_kinds = {clue["kind"] for clue in js_snapshot.discovered_clues}
    ws_kinds = {clue["kind"] for clue in ws_snapshot.discovered_clues}
    assert "js" in js_kinds
    assert "socket" not in js_kinds
    assert ws_kinds == {"socket"}


async def test_zero_tool_finalize_requires_tool_or_explicit_blocked_reason(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client, "guard-zero-tool@example.com", safety_policy={"max_concurrency": 1}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "派发两个方向",
            "branches": [
                {"title": "订单数据检查", "objective": "检查订单接口"},
                {"title": "用户资料检查", "objective": "检查用户接口"},
            ],
        },
        {"action": "finalize", "summary": "空手交卷"},
        {"action": "assign", "task": "Probe order endpoint", "goal": "订单接口"},
        {"action": "finalize", "summary": "订单方向完成", "blocked_reason": "无可用登录凭证"},
        {"action": "finalize", "summary": "用户方向完成", "blocked_reason": "需要登录凭证"},
        {"action": "finalize", "summary": "复盘收敛：无新增高价值方向。"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/orders"},
            "rationale": "probe",
        },
    )
    gateway = FakeGateway()

    async def not_found(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = not_found
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    nodes = await _nodes(db_session, engagement_id)
    rejected = [node for node in nodes if (node.payload or {}).get("reason") == "NO_TOOL_EXECUTION"]
    assert len(rejected) == 1
    assert rejected[0].branch_name != "main"
    assert "blocked_reason" in (rejected[0].payload or {})["feedback"]
    assert len(gateway.replay_calls) == 1
    branches = await _branches(db_session, engagement_id)
    assert all(branch.status is ExplorationBranchStatus.COMPLETED for branch in branches)


async def test_stalled_child_branch_is_paused_without_killing_other_branches(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client, "guard-stall-branch@example.com", safety_policy={"max_concurrency": 1}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "派发两个方向",
            "branches": [
                {"title": "重复探测分支", "objective": "重复探测同一地址"},
                {"title": "正常结束分支", "objective": "记录阻塞原因"},
            ],
        },
        {"action": "assign", "task": "重复探测", "goal": "循环"},
        {"action": "assign", "task": "重复探测", "goal": "循环"},
        {"action": "assign", "task": "重复探测", "goal": "循环"},
        {"action": "assign", "task": "重复探测", "goal": "循环"},
        {"action": "finalize", "summary": "正常分支完成", "blocked_reason": "当前需要登录凭证"},
        {"action": "finalize", "summary": "复盘收敛：两个方向结束后无新增线索。"},
    )
    duplicate_call = {
        "tool": "replay_http",
        "arguments": {"method": "GET", "url": "https://target.example/login"},
        "rationale": "probe",
    }
    router.push(
        "OPERATOR", duplicate_call, duplicate_call, duplicate_call, duplicate_call
    )
    gateway = FakeGateway()

    async def not_found(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = not_found
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    branches = await _branches(db_session, engagement_id)
    stalled, completed = branches
    assert stalled.status is ExplorationBranchStatus.PAUSED
    assert "自动暂停该分支" in (stalled.summary or "")
    assert completed.status is ExplorationBranchStatus.COMPLETED
    assert len(gateway.replay_calls) == 1
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED
    nodes = await _nodes(db_session, engagement_id)
    stall_nodes = [
        node
        for node in nodes
        if (node.payload or {}).get("stalled") is True
        and (node.payload or {}).get("reason") == "BRANCH_STALLED"
    ]
    assert len(stall_nodes) == 1


def test_derive_branch_specs_skips_websocket_without_tool_or_credentials() -> None:
    snapshot = CheckpointStateSnapshot(
        discovered_clues=[
            {"kind": "js", "value": "/assets/app.js"},
            {"kind": "api_base", "value": "https://target.example/zcy-admin"},
            {"kind": "socket", "value": "wss://target.example/ws"},
        ]
    )
    titles = [spec.title for spec in derive_branch_specs(snapshot)]
    assert "WebSocket 接口安全测试" not in titles
    assert titles == [
        "前端 JS 路由与接口提取",
        "后台接口与鉴权排查（/zcy-admin）",
    ]
    with_tool = [
        spec.title
        for spec in derive_branch_specs(snapshot, websocket_tool_available=True)
    ]
    assert "WebSocket 接口安全测试" in with_tool
    with_auth = [
        spec.title for spec in derive_branch_specs(snapshot, has_auth_context=True)
    ]
    assert "WebSocket 接口安全测试" in with_auth
