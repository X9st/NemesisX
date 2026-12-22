"""Multi-round wave planning: planner review loop, dedupe convergence and stop-loss."""

from __future__ import annotations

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
from app.engine.exploration import (
    CHILD_DISPATCH_FORBIDDEN_MESSAGE,
    MAX_BRANCHES_DEFAULT,
    BranchSpec,
    effective_max_branches,
    prepare_branch_specs,
)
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
    client: AsyncClient, email: str, *, safety_policy: dict[str, Any] | None = None
) -> uuid.UUID:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Wave WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "多轮波次任务",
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
                .order_by(ExplorationBranch.wave.asc(), ExplorationBranch.priority.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def _plan_nodes(db_session: AsyncSession, engagement_id: uuid.UUID) -> list[CheckpointNode]:
    rows = (
        (
            await db_session.execute(
                select(CheckpointNode)
                .where(
                    CheckpointNode.engagement_id == engagement_id,
                    CheckpointNode.node_type == CheckpointNodeType.PLAN,
                    CheckpointNode.branch_name == "main",
                )
                .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def test_multi_wave_dispatch_from_new_clue_then_converge(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client,
        "wave-loop@example.com",
        safety_policy={"max_concurrency": 1, "max_branches": 0},
    )
    gateway = FakeGateway()
    homepage = (
        '<html><script src="/assets/admin.js"></script>'
        '<form action="/login" method="post"></form></html>'
    )

    async def responder(**call: Any) -> ReplayOutcome:
        if call["url"] == "https://target.example/":
            return ReplayOutcome(status_code=200, body=homepage, url=call["url"], method="GET")
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = responder
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "第 1 轮规划：派发首页与前端线索提取",
            "branches": [
                {
                    "title": "前端 JS 路由与接口提取",
                    "objective": "拉取首页并提取前端 JS 路由线索",
                },
            ],
        },
        {"action": "assign", "task": "Fetch homepage", "goal": "提取前端线索"},
        {"action": "finalize", "summary": "前端线索初步提取完成"},
        {"action": "finalize", "summary": "已记录前端 JS 与登录入口线索"},
        {
            "action": "dispatch",
            "summary": "第 2 轮复盘规划：发现 admin.js 与登录入口，派发新的深挖方向",
            "branches": [
                {
                    "title": "后台管理登录接口越权排查",
                    "objective": "验证 /login 与后台登录接口的越权与认证绕过",
                },
            ],
        },
        {
            "action": "finalize",
            "summary": "后台登录方向无新增高价值线索",
            "blocked_reason": "需要有效账号",
        },
        {
            "action": "finalize",
            "summary": "第 3 轮复盘收敛：攻击面已充分覆盖，无新增高价值方向，任务结束。",
        },
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/"},
            "rationale": "fetch homepage",
        },
    )
    router.push("VERIFIER", {"confirmed": False, "confidence": 0.1})
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason is None
    assert summary.final_summary == (
        "第 3 轮复盘收敛：攻击面已充分覆盖，无新增高价值方向，任务结束。"
    )
    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == [
        "前端 JS 路由与接口提取",
        "后台管理登录接口越权排查",
    ]
    assert [branch.wave for branch in branches] == [1, 2]
    assert all(branch.status is ExplorationBranchStatus.COMPLETED for branch in branches)

    strategist_requests = router.requests_for("STRATEGIST")
    assert len(strategist_requests) == 7
    review_prompt = strategist_requests[4].messages[0].content
    assert "波次复盘输入" in review_prompt
    assert "历史已探索方向清单" in review_prompt
    assert "/assets/admin.js" in review_prompt
    assert "前端线索初步提取完成" in review_prompt or "已记录前端 JS" in review_prompt
    final_prompt = strategist_requests[6].messages[0].content
    assert "当前连续无产出波次：1/2" in final_prompt

    plans = await _plan_nodes(db_session, engagement_id)
    rounds = [
        node
        for node in plans
        if isinstance(node.payload, dict) and "plan_round" in node.payload
    ]
    assert [node.payload["plan_round"] for node in rounds] == [1, 2, 3]
    assert rounds[0].payload["wave_review"] is False
    assert rounds[0].payload["dispatched_details"][0]["branch_name"] == branches[0].branch_name
    review_dispatch = rounds[1].payload
    assert review_dispatch["wave_review"] is True
    assert review_dispatch["converged"] is False
    assert review_dispatch["wave_stats"]["has_output"] is True
    assert any(
        clue["value"] == "/assets/admin.js" for clue in review_dispatch["new_clues"]
    )
    assert review_dispatch["dispatched_branches"] == ["后台管理登录接口越权排查"]
    assert review_dispatch["dispatched_details"][0]["wave"] == 2
    final_round = rounds[2].payload
    assert final_round["wave_review"] is True
    assert final_round["converged"] is True
    assert final_round["convergence_reason"] == "PLANNER_FINALIZE"
    assert final_round["wave_stats"]["has_output"] is False
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED


async def test_duplicate_dispatch_in_wave_review_converges(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client,
        "wave-dedupe@example.com",
        safety_policy={"max_concurrency": 1},
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "第 1 轮规划：派发前端 JS 方向",
            "branches": [
                {"title": "前端 JS 路由与接口提取", "objective": "拉取 app.js 提取接口"},
            ],
        },
        {"action": "finalize", "summary": "前端方向完成", "blocked_reason": "无可用脚本工具"},
        {
            "action": "dispatch",
            "summary": "第 2 轮复盘规划：再次派发相同前端方向",
            "branches": [
                {"title": "前端 JS 路由与接口提取", "objective": "重新拉取 app.js 提取接口"},
            ],
        },
    )
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.final_summary == (
        "本轮复盘规划派发的方向全部与历史探索语义重复，无新增高价值方向，攻击面已收敛。"
    )
    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == ["前端 JS 路由与接口提取"]
    plans = await _plan_nodes(db_session, engagement_id)
    review = [node for node in plans if (node.payload or {}).get("wave_review") is True]
    assert len(review) == 1
    payload = review[0].payload or {}
    assert payload["converged"] is True
    assert payload["convergence_reason"] == "DUPLICATE_DIRECTIONS"
    assert payload["dispatched_branches"] == []
    assert len(router.requests_for("STRATEGIST")) == 3


async def test_consecutive_no_output_waves_auto_converge(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client,
        "wave-stop-loss@example.com",
        safety_policy={"max_concurrency": 1},
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "第 1 轮规划：派发方向 A",
            "branches": [{"title": "方向 A 接口检查", "objective": "检查接口 A"}],
        },
        {"action": "finalize", "summary": "方向 A 无新产出", "blocked_reason": "无可用凭证"},
        {
            "action": "dispatch",
            "summary": "第 2 轮复盘规划：继续派发方向 B",
            "branches": [{"title": "方向 B 登录流程检查", "objective": "检查登录流程 B"}],
        },
        {"action": "finalize", "summary": "方向 B 无新产出", "blocked_reason": "无可用凭证"},
        {
            "action": "dispatch",
            "summary": "第 3 轮复盘规划仍尝试派发方向 C",
            "branches": [{"title": "方向 C 静态资源检查", "objective": "检查静态资源 C"}],
        },
    )
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.final_summary == (
        "连续 2 个波次无新增漏洞、线索、资产或凭证，攻击面已饱和，任务自动收敛。"
    )
    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == ["方向 A 接口检查", "方向 B 登录流程检查"]
    assert [branch.wave for branch in branches] == [1, 2]
    plans = await _plan_nodes(db_session, engagement_id)
    reviews = [node for node in plans if (node.payload or {}).get("wave_review") is True]
    assert [node.payload["plan_round"] for node in reviews] == [2, 3]
    last_payload = reviews[-1].payload or {}
    assert last_payload["converged"] is True
    assert last_payload["convergence_reason"] == "NO_OUTPUT_SATURATION"
    assert last_payload["dispatched_branches"] == []
    assert last_payload["idle_wave_streak"] == 2
    stop_prompt = router.requests_for("STRATEGIST")[4].messages[0].content
    assert "【自动止损】" in stop_prompt
    assert "连续 2 个波次" in stop_prompt
    assert router.requests_for("STRATEGIST")[-1].messages[0].content == stop_prompt


async def test_worker_dispatch_still_rejected_in_wave_flow(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _setup(
        client,
        "wave-worker-guard@example.com",
        safety_policy={"max_concurrency": 1},
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "第 1 轮规划：派发一个 Worker",
            "branches": [{"title": "订单接口越权验证", "objective": "验证订单接口越权"}],
        },
        {
            "action": "dispatch",
            "summary": "Worker 试图自行派发子方向",
            "branches": [{"title": "用户资料接口检查", "objective": "检查用户接口"}],
        },
        {"action": "finalize", "summary": "订单方向完成", "blocked_reason": "需要登录凭证"},
        {"action": "finalize", "summary": "复盘收敛：无新增高价值方向。"},
    )
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    branches = await _branches(db_session, engagement_id)
    assert [branch.title for branch in branches] == ["订单接口越权验证"]
    plans = await _plan_nodes(db_session, engagement_id)
    nodes = list(
        (
            await db_session.execute(
                select(CheckpointNode).where(CheckpointNode.engagement_id == engagement_id)
            )
        )
        .scalars()
        .all()
    )
    rejected = [node for node in nodes if (node.payload or {}).get("dispatch_rejected") is True]
    assert len(rejected) == 1
    assert rejected[0].branch_name != "main"
    assert (rejected[0].payload or {})["feedback"] == CHILD_DISPATCH_FORBIDDEN_MESSAGE
    assert len([node for node in plans if (node.payload or {}).get("wave_review") is True]) == 1
    assert len(router.requests_for("STRATEGIST")) == 4


async def test_max_branches_zero_unlimited_and_schema_validation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    token, _ = await register(client, "wave-branches@example.com")
    workspace = await create_workspace(client, token, "Wave Branch WS")
    base_body: dict[str, Any] = {
        "name": "无限分支任务",
        "description": "https://target.example",
        "operation_mode": "ACTIVE_VERIFY",
        "safety_policy": {"max_branches": 0},
    }
    created = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json=base_body,
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    assert created.json()["data"]["safety_policy"]["max_branches"] == 0
    engagement_id = uuid.UUID(created.json()["data"]["id"])
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    assert effective_max_branches(engagement) == 0
    assert MAX_BRANCHES_DEFAULT == 0
    assert effective_max_branches(engagement, 20) == 0

    invalid = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={**base_body, "safety_policy": {"max_branches": -1}},
        headers=bearer(token),
    )
    assert invalid.status_code == 422, invalid.text

    for index in range(13):
        db_session.add(
            ExplorationBranch(
                engagement_id=engagement_id,
                branch_name=f"auto-history-{index}",
                title=f"历史方向 {index}",
                objective=f"历史目标 {index}",
                source=ExplorationBranchSource.AUTO,
                status=ExplorationBranchStatus.COMPLETED,
                priority=index,
                wave=1,
            )
        )
    await db_session.flush()
    specs, rejection = await prepare_branch_specs(
        db_session,
        engagement=engagement,
        specs=[BranchSpec(title="第 14 个新方向", objective="继续深挖新线索")],
        max_branches=effective_max_branches(engagement),
    )
    assert rejection is None
    assert [spec.title for spec in specs] == ["第 14 个新方向"]

    capped = Engagement(
        workspace_id=engagement.workspace_id,
        name="显式上限任务",
        safety_policy={"max_branches": 20},
    )
    assert effective_max_branches(capped) == 20
    assert effective_max_branches(None) == 0
