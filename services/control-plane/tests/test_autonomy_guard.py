"""Autonomy guards: duplicate request interception, finalize self-check, prompt rules."""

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

DUPLICATE_MESSAGE = "该请求已执行过，请转向新的路径或 JS 文件分析"


def _orchestrator(router: Any, gateway: Any, **config_kwargs: Any) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(**config_kwargs),
    )


async def _create_engagement(
    client: AsyncClient,
    *,
    email: str,
    safety_policy: dict[str, Any] | None = None,
    description: str = "Find IDOR on order details",
) -> uuid.UUID:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Guard WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "Guard Engagement",
            "description": description,
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": safety_policy or {},
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["data"]["id"])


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


async def test_duplicate_replay_http_is_intercepted_and_fed_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _create_engagement(
        client, email="guard-dup@example.com", safety_policy={"max_steps": 10}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "probe order detail", "goal": "IDOR"},
        {"action": "assign", "task": "probe same order again", "goal": "IDOR"},
        {"action": "finalize", "summary": "done"},
    )
    duplicate_call = {
        "tool": "replay_http",
        "arguments": {"method": "GET", "url": "http://127.0.0.1:8000/api/v1/orders/10086"},
        "rationale": "probe",
    }
    router.push("OPERATOR", duplicate_call, duplicate_call)
    gateway = FakeGateway()

    async def not_found(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(
            status_code=404,
            body="not found",
            url=call["url"],
            method="GET",
        )

    gateway.replay_responder = not_found
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.steps_executed == 2
    assert len(gateway.replay_calls) == 1
    assert len(router.requests_for("OPERATOR")) == 2
    nodes = await _nodes(db_session, engagement_id)
    tool_nodes = [node for node in nodes if node.node_type is CheckpointNodeType.TOOL_CALL]
    assert len(tool_nodes) == 2
    assert (tool_nodes[0].payload or {})["result"]["status_code"] == 404
    second_result = (tool_nodes[1].payload or {})["result"]
    assert second_result["error"] == DUPLICATE_MESSAGE
    assert second_result["duplicate"] is True
    second_memory = (tool_nodes[1].state_snapshot or {}).get("working_memory_summary") or ""
    assert DUPLICATE_MESSAGE in second_memory
    next_strategist_prompt = router.requests_for("STRATEGIST")[2].messages[0].content
    assert DUPLICATE_MESSAGE in next_strategist_prompt


async def test_finalize_guard_nudges_once_when_clues_remain(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _create_engagement(
        client,
        email="guard-finalize@example.com",
        safety_policy={"max_steps": 12},
        description="Assess https://target.example",
    )
    homepage = (
        '<html><script>window.SITE_CONFIG={"apiURL":"https://target.example/zcy-admin"}'
        '</script><script src="/assets/app.js"></script></html>'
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
        {"action": "assign", "task": "Fetch homepage", "goal": "map attack surface"},
        {"action": "finalize", "summary": "首页探测完成，暂未发现漏洞"},
        {"action": "assign", "task": "Fetch /assets/app.js and extract API routes", "goal": "API"},
        {"action": "finalize", "summary": "已分析 JS 与 API 后结束"},
        {
            "action": "finalize",
            "summary": "前端 JS 路由提取完成",
            "blocked_reason": "无可用脚本工具，已梳理静态线索",
        },
        {
            "action": "finalize",
            "summary": "后台接口鉴权排查完成",
            "blocked_reason": "匿名接口需登录凭证后继续",
        },
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/"},
            "rationale": "fetch homepage",
        },
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/assets/app.js"},
            "rationale": "fetch js bundle",
        },
    )
    router.push("VERIFIER", {"confirmed": False, "confidence": 0.1})
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert [request.role for request in router.requests] == [
        "STRATEGIST",
        "OPERATOR",
        "VERIFIER",
        "STRATEGIST",
        "STRATEGIST",
        "OPERATOR",
        "STRATEGIST",
        "STRATEGIST",
        "STRATEGIST",
    ]
    assert len(gateway.replay_calls) == 2
    assert gateway.replay_calls[1]["url"].endswith("/assets/app.js")
    nodes = await _nodes(db_session, engagement_id)
    rejected = [
        node for node in nodes if (node.payload or {}).get("finalize_rejected") is True
    ]
    assert len(rejected) == 1
    assert (rejected[0].payload or {})["reason"] == "SELF_CHECK_REQUIRED"
    rejected_memory = (rejected[0].state_snapshot or {}).get("working_memory_summary") or ""
    assert "[系统自检]" in rejected_memory
    assert "apiURL" in rejected_memory
    assert "app.js" in rejected_memory
    nudge_prompt = router.requests_for("STRATEGIST")[2].messages[0].content
    assert "[系统自检]" in nudge_prompt
    assert summary.final_summary == "后台接口鉴权排查完成"


async def test_safety_policy_note_and_deep_dive_rules_injected(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    note = "使用或结合 src-hunt skill 深度挖掘 https://target.example/zcy-admin，禁止提前结束。"
    engagement_id = await _create_engagement(
        client,
        email="guard-prompt@example.com",
        safety_policy={"max_steps": 10, "note": note},
        description="https://target.example",
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Probe target root", "goal": "map surface"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "http://127.0.0.1:8000/health"},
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
    strategist_prompt = router.requests_for("STRATEGIST")[0].messages[0].content
    assert note in strategist_prompt
    assert "Deep-dive obligation" in strategist_prompt
    assert "front-end JS bundles" in strategist_prompt
    assert "No duplicate requests" in strategist_prompt
    assert "Refuse empty conclusions" in strategist_prompt
    assert router.requests_for("STRATEGIST")[0].metadata["prompt_version"] == "v3"

    operator_prompt = router.requests_for("OPERATOR")[0].messages[0].content
    assert "Never call replay_http with the exact same URL" in operator_prompt
    assert "Attempted action hashes" in operator_prompt
    assert router.requests_for("OPERATOR")[0].metadata["prompt_version"] == "v2"

    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED


async def test_semantically_duplicate_homepage_variants_are_intercepted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    engagement_id = await _create_engagement(
        client, email="guard-variants@example.com", safety_policy={"max_steps": 10}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "fetch home", "goal": "map surface"},
        {"action": "assign", "task": "refetch home with cache buster", "goal": "map surface"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/"},
            "rationale": "home",
        },
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/index.html?_r=abc"},
            "rationale": "cache-busted home",
        },
    )
    gateway = FakeGateway()

    async def not_found(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = not_found
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert len(gateway.replay_calls) == 1
    assert gateway.replay_calls[0]["url"] == "https://target.example/"
    nodes = await _nodes(db_session, engagement_id)
    tool_nodes = [node for node in nodes if node.node_type is CheckpointNodeType.TOOL_CALL]
    assert len(tool_nodes) == 2
    second_result = (tool_nodes[1].payload or {})["result"]
    assert second_result["duplicate"] is True
    assert second_result["error"] == DUPLICATE_MESSAGE
    prompt = router.requests_for("STRATEGIST")[2].messages[0].content
    assert DUPLICATE_MESSAGE in prompt
