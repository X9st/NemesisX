"""Planner auto-dispatched exploration branches and sequential execution tests."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    CheckpointNodeType,
    EngagementStatus,
    ExplorationBranchSource,
    ExplorationBranchStatus,
)
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.engine.exploration import MAX_BRANCH_MEMORY_CHARS, build_child_snapshot
from app.engine.llm_router import LLMRequest, LLMResponse, LLMUsage
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import ReplayOutcome
from app.engine.state import CheckpointStateSnapshot
from app.engine.tools import build_default_tool_registry
from app.events import EVENT_CHECKPOINT_CREATED, EVENT_ENGAGEMENT_STATUS, InMemoryEventBus
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


def _orchestrator(
    router: Any, gateway: Any, *, events: Any = None, **config_kwargs: Any
) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(**config_kwargs),
        events=events,
    )


async def _setup(
    client: AsyncClient, email: str, *, safety_policy: dict[str, Any] | None = None
) -> tuple[str, uuid.UUID]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Branch WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "分支探索任务",
            "description": "https://target.example",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": safety_policy or {},
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, uuid.UUID(response.json()["data"]["id"])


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


async def test_planner_auto_dispatches_and_runs_exploration_branches(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    token, engagement_id = await _setup(
        client, "branch-auto@example.com", safety_policy={"max_concurrency": 1}
    )
    homepage = (
        '<html><head><script>window.SITE_CONFIG={"apiURL":"https://target.example/zcy-admin",'
        '"socketURL":"wss://target.example/ws"};</script>'
        '<script src="/assets/app.js"></script></head><body>home</body></html>'
    )
    gateway = FakeGateway()

    async def responder(**call: Any) -> ReplayOutcome:
        if call["url"].rstrip("/").endswith("target.example"):
            return ReplayOutcome(status_code=200, body=homepage, url=call["url"], method="GET")
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = responder
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Fetch homepage", "goal": "map surface"},
        {"action": "finalize", "summary": "初始测绘完成（被自检拦截）"},
        {"action": "finalize", "summary": "初始测绘完成"},
        {
            "action": "finalize",
            "summary": "前端 JS 分支完成",
            "blocked_reason": "当前无可用脚本沙箱，已完成静态线索梳理",
        },
        {
            "action": "finalize",
            "summary": "后台接口分支完成",
            "blocked_reason": "匿名基线已确认需登录凭证后继续",
        },
        {"action": "finalize", "summary": "复盘收敛：攻击面已充分覆盖，无新增高价值方向。"},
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
    assert summary.terminal_reason is None
    assert summary.final_summary == "复盘收敛：攻击面已充分覆盖，无新增高价值方向。"
    assert len(router.requests_for("STRATEGIST")) == 6

    branches = await _branches(db_session, engagement_id)
    titles = [branch.title for branch in branches]
    # No WebSocket tool / credentials in this run → heuristic skips the WS branch.
    assert titles == [
        "前端 JS 路由与接口提取",
        "后台接口与鉴权排查（/zcy-admin）",
    ]
    assert all(branch.source is ExplorationBranchSource.AUTO for branch in branches)
    assert all(branch.status is ExplorationBranchStatus.COMPLETED for branch in branches)
    assert all(branch.branch_name.startswith("auto-") for branch in branches)
    assert all(branch.root_checkpoint_id is not None for branch in branches)
    assert [branch.summary for branch in branches] == [
        "前端 JS 分支完成",
        "后台接口分支完成",
    ]

    nodes = await _nodes(db_session, engagement_id)
    main_finalize = [
        node
        for node in nodes
        if node.branch_name == "main"
        and node.node_type is CheckpointNodeType.PLAN
        and (node.payload or {}).get("finalized") is True
        and (node.payload or {}).get("wave_review") is not True
    ]
    assert len(main_finalize) == 1
    assert (main_finalize[0].payload or {})["dispatched_branches"] == titles
    assert (main_finalize[0].payload or {})["plan_round"] == 1
    reviews = [
        node
        for node in nodes
        if node.branch_name == "main"
        and node.node_type is CheckpointNodeType.PLAN
        and (node.payload or {}).get("wave_review") is True
    ]
    assert len(reviews) == 1
    review_payload = reviews[0].payload or {}
    assert review_payload["plan_round"] == 2
    assert review_payload["converged"] is True
    assert review_payload["convergence_reason"] == "PLANNER_FINALIZE"
    assert review_payload["wave_stats"]["has_output"] is False
    branch_finalizes = [
        node
        for node in nodes
        if node.branch_name != "main"
        and node.node_type is CheckpointNodeType.PLAN
        and (node.payload or {}).get("finalized") is True
    ]
    assert [node.branch_name for node in branch_finalizes] == [
        branch.branch_name for branch in branches
    ]
    assert [node.payload["summary"] for node in branch_finalizes] == [
        "前端 JS 分支完成",
        "后台接口分支完成",
    ]
    root_ids = {branch.root_checkpoint_id for branch in branches}
    root_nodes = {node.id: node for node in nodes if node.id in root_ids}
    for branch in branches:
        root = root_nodes[branch.root_checkpoint_id]
        assert (root.payload or {})["branch_title"] == branch.title
        assert (root.payload or {})["branch_source"] == "AUTO"
        assert root.state_snapshot["step_count"] == 0
        assert root.state_snapshot["active_goals"] == [branch.objective]

    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED

    listed = await client.get(
        f"/api/v1/engagements/{engagement_id}/branches", headers=bearer(token)
    )
    assert listed.status_code == 200, listed.text
    payload = listed.json()["data"]
    assert [item["title"] for item in payload] == titles
    assert all(item["source"] == "AUTO" for item in payload)
    assert all(item["status"] == "COMPLETED" for item in payload)
    assert all(item["steps"] == 0 for item in payload)


async def test_planner_dispatch_action_creates_titled_branches(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _token, engagement_id = await _setup(
        client, "branch-dispatch@example.com", safety_policy={"max_concurrency": 1}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "初始测绘完成，按方向拆分",
            "branches": [
                {"title": "前端 JS 路由提取", "objective": "拉取 app.js 提取接口"},
                {
                    "title": "后台接口鉴权排查（/zcy-admin）",
                    "objective": "验证未授权访问与越权",
                },
            ],
        },
        {
            "action": "finalize",
            "summary": "JS 方向完成",
            "blocked_reason": "无可用脚本工具，已记录静态线索",
        },
        {
            "action": "finalize",
            "summary": "后台方向完成",
            "blocked_reason": "需要登录凭证后继续测试",
        },
        {"action": "finalize", "summary": "复盘收敛：两个方向已完成。"},
    )
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.final_summary == "复盘收敛：两个方向已完成。"
    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == [
        "前端 JS 路由提取",
        "后台接口鉴权排查（/zcy-admin）",
    ]
    assert all(branch.source is ExplorationBranchSource.AUTO for branch in branches)
    assert all(branch.status is ExplorationBranchStatus.COMPLETED for branch in branches)
    assert [branch.objective for branch in branches] == [
        "拉取 app.js 提取接口",
        "验证未授权访问与越权",
    ]
    nodes = await _nodes(db_session, engagement_id)
    branch_finalizes = [
        node
        for node in nodes
        if node.branch_name != "main"
        and node.node_type is CheckpointNodeType.PLAN
        and (node.payload or {}).get("finalized") is True
    ]
    assert len(branch_finalizes) == 2
    assert (branch_finalizes[0].payload or {})["summary"] == "JS 方向完成"
    assert (branch_finalizes[1].payload or {})["summary"] == "后台方向完成"
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED


class ConcurrentBranchRouter:
    """Async test double driving 5 branch tasks concurrently via dispatch action."""

    def __init__(self) -> None:
        self.dispatched = False
        self.state: dict[Any, dict[str, Any]] = {}
        self.counter = 0
        self.active = 0
        self.max_active = 0
        self.requests: list[LLMRequest] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        metadata = request.metadata if isinstance(request.metadata, dict) else {}
        if metadata.get("prompt_role") == "planning_intake":
            return LLMResponse(
                content=json.dumps({"goals": [], "constraints": []}, ensure_ascii=False),
                endpoint_id="concurrent",
                provider="MOCK",
                model="scripted",
                usage=LLMUsage(prompt_tokens=5, completion_tokens=5),
                latency_ms=1,
                invocation_log_ids=[],
            )
        if request.role == "STRATEGIST":
            task_key = asyncio.current_task()
            state = self.state.setdefault(task_key, {})
            prompt = request.messages[0].content if request.messages else ""
            if "波次复盘输入" in prompt:
                content = json.dumps(
                    {
                        "action": "finalize",
                        "summary": "复盘收敛：并发分支全部结束，无新增高价值方向。",
                    },
                    ensure_ascii=False,
                )
            elif not self.dispatched:
                self.dispatched = True
                content = json.dumps(
                    {
                        "action": "dispatch",
                        "summary": "并发派发 5 个探索方向",
                        "branches": [
                            {"title": f"并发方向{i}", "objective": f"目标{i}"}
                            for i in range(1, 6)
                        ],
                    },
                    ensure_ascii=False,
                )
            elif "url" not in state:
                self.counter += 1
                state["url"] = f"http://127.0.0.1:8000/branch-{self.counter}"
                self.active += 1
                self.max_active = max(self.max_active, self.active)
                await asyncio.sleep(0.04)
                self.active -= 1
                content = json.dumps(
                    {
                        "action": "assign",
                        "task": f"probe {state['url']}",
                        "goal": "branch",
                    },
                    ensure_ascii=False,
                )
            else:
                content = json.dumps(
                    {
                        "action": "finalize",
                        "summary": f"完成 {state['url']}",
                        "blocked_reason": "本地探测已完成，后续需登录凭证",
                    },
                    ensure_ascii=False,
                )
        elif request.role == "OPERATOR":
            task_key = asyncio.current_task()
            url = self.state[task_key]["url"]
            content = json.dumps(
                {
                    "tool": "replay_http",
                    "arguments": {"method": "GET", "url": url},
                    "rationale": "probe branch",
                },
                ensure_ascii=False,
            )
        else:
            content = json.dumps({"confirmed": False, "confidence": 0.1})
        return LLMResponse(
            content=content,
            endpoint_id="concurrent",
            provider="MOCK",
            model="scripted",
            usage=LLMUsage(prompt_tokens=5, completion_tokens=5),
            latency_ms=1,
            invocation_log_ids=[],
        )

    async def aclose(self) -> None:
        return None

    def health_snapshot(self) -> dict[str, Any]:
        return {}

    def requests_for(self, role: str) -> list[LLMRequest]:
        return [request for request in self.requests if request.role == role]


async def test_parallel_branches_respect_max_concurrency_and_isolate_state(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _token, engagement_id = await _setup(
        client, "branch-parallel@example.com", safety_policy={"max_concurrency": 2}
    )
    router = ConcurrentBranchRouter()
    gateway = FakeGateway()
    replay_engagement_ids: list[str] = []

    async def responder(**call: Any) -> ReplayOutcome:
        replay_engagement_ids.append(call["engagement_id"])
        await asyncio.sleep(0.01)
        return ReplayOutcome(
            status_code=404,
            body=f"not found {call['url']}",
            url=call["url"],
            method="GET",
        )

    gateway.replay_responder = responder
    bus = InMemoryEventBus()
    orchestrator = _orchestrator(router, gateway, events=bus, max_concurrency=3)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    # safety_policy.max_concurrency=2 overrides the config default of 3.
    assert router.max_active == 2
    assert len(router.requests_for("OPERATOR")) == 5
    assert len(gateway.replay_calls) == 5
    assert set(replay_engagement_ids) == {str(engagement_id)}

    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == [f"并发方向{i}" for i in range(1, 6)]
    assert all(branch.status is ExplorationBranchStatus.COMPLETED for branch in branches)
    assert {branch.summary for branch in branches} == {
        f"完成 http://127.0.0.1:8000/branch-{i}" for i in range(1, 6)
    }

    nodes = await _nodes(db_session, engagement_id)
    branch_names = {branch.branch_name for branch in branches}
    root_ids = {branch.root_checkpoint_id for branch in branches}
    tool_nodes = [
        node
        for node in nodes
        if node.node_type is CheckpointNodeType.TOOL_CALL and node.branch_name in branch_names
    ]
    assert len(tool_nodes) == 5
    urls_by_branch: dict[str, set[str]] = {}
    for node in tool_nodes:
        url = str((node.payload or {}).get("arguments", {}).get("url") or "")
        urls_by_branch.setdefault(node.branch_name, set()).add(url)
        # Each branch observation only contains its own target URL.
        memory = (node.state_snapshot or {}).get("working_memory_summary") or ""
        assert url in memory
        other_urls = {
            f"http://127.0.0.1:8000/branch-{i}"
            for i in range(1, 6)
            if f"http://127.0.0.1:8000/branch-{i}" != url
        }
        assert not any(other in memory for other in other_urls)
    assert len(urls_by_branch) == 5
    assert all(len(urls) == 1 for urls in urls_by_branch.values())
    root_snapshots = {
        node.id: node for node in nodes if node.id in root_ids
    }
    assert len(root_snapshots) == 5
    goals = {
        tuple((node.state_snapshot or {}).get("active_goals") or [])
        for node in root_snapshots.values()
    }
    assert goals == {(f"目标{i}",) for i in range(1, 6)}

    events = bus.buffered(str(engagement_id))
    checkpoint_events = [
        event for event in events if event.type == EVENT_CHECKPOINT_CREATED
    ]
    event_branches = {
        str((event.data or {}).get("branch_name"))
        for event in checkpoint_events
        if (event.data or {}).get("node_type") in {"TOOL_CALL", "PLAN"}
    }
    assert branch_names <= event_branches
    status_events = [
        event.data["status"]
        for event in events
        if event.type == EVENT_ENGAGEMENT_STATUS
    ]
    assert status_events[-1] == "COMPLETED"


def test_build_child_snapshot_embeds_task_rules_within_memory_cap() -> None:
    source = CheckpointStateSnapshot(
        active_goals=["https://target.example", "Find IDOR"],
        working_memory_summary="long parent memory that should not leak verbatim",
        discovered_clues=[{"kind": "js", "value": "/assets/app.js"}],
    )
    rules = "测试账号 auditor / Demo#2026；禁止提交订单；禁止执行 DROP TABLE"

    snapshot = build_child_snapshot(source, "前端 JS 路由提取", "拉取 app.js", rules=rules)

    memory = snapshot.working_memory_summary
    assert "目标范围：" in memory
    assert "[探索方向] 前端 JS 路由提取：拉取 app.js" in memory
    assert f"任务规则：{rules}" in memory
    assert "long parent memory" not in memory
    assert len(memory) <= MAX_BRANCH_MEMORY_CHARS

    empty_rules = build_child_snapshot(source, "前端 JS 路由提取", "拉取 app.js")
    assert "任务规则：" not in empty_rules.working_memory_summary

    long_rules = "规则" * 1500
    capped = build_child_snapshot(source, "标题", "目标", rules=long_rules)
    capped_memory = capped.working_memory_summary
    assert "任务规则：规则" in capped_memory
    assert "…" in capped_memory
    assert len(capped_memory) <= MAX_BRANCH_MEMORY_CHARS
