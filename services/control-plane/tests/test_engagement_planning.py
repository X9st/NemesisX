"""Phase 1 tests: goals/constraints CRUD, scope rules, intake and prompt injection."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.planning import EngagementConstraint, EngagementGoal
from app.domain.services.scope_service import derive_scope_rules
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import HubRunnerGateway, ReplayOutcome
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from app.infra.runner_hub import RunnerSessionHub
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_workspace, register


def _orchestrator(router: Any, gateway: Any) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(),
    )


async def _create_engagement(
    client: AsyncClient,
    email: str,
    *,
    description: str = "https://target.example",
    note: str | None = None,
) -> tuple[str, str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Planning WS")
    safety = {"note": note} if note is not None else {}
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "规划测试任务",
            "description": description,
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": safety,
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], response.json()["data"]["id"]


def test_derive_scope_rules_never_allows_negated_domains() -> None:
    specs = derive_scope_rules(
        "允许测试 https://ok.example.edu.cn 与 10.1.2.3；"
        "禁止测绘 https://hospital.example.com 和 gov.cn；"
        "不要测试 evil.com；排除 bad.edu.cn；"
        "不允许访问 denied.example.net。但允许访问 good.example.org"
    )
    allowed = {
        spec.pattern for spec in specs if spec.effect.value == "ALLOW"
    }
    assert "ok.example.edu.cn" in allowed
    assert "*.ok.example.edu.cn" in allowed
    assert "good.example.org" in allowed
    assert "10.1.2.3/32" in allowed
    for negated in (
        "hospital.example.com",
        "gov.cn",
        "evil.com",
        "bad.edu.cn",
        "denied.example.net",
    ):
        assert not any(negated in pattern for pattern in allowed)


async def test_goals_and_constraints_crud(client: AsyncClient) -> None:
    token, _workspace_id, engagement_id = await _create_engagement(
        client, "planning-crud@example.com"
    )
    headers = bearer(token)
    base = f"/api/v1/engagements/{engagement_id}"

    created_goal = await client.post(
        f"{base}/goals",
        json={"title": "  验证订单接口 SQL 注入  ", "vuln_class": "SQLi"},
        headers=headers,
    )
    assert created_goal.status_code == 201, created_goal.text
    goal = created_goal.json()["data"]
    assert goal["title"] == "验证订单接口 SQL 注入"
    assert goal["vuln_class"] == "SQLi"
    assert goal["status"] == "PENDING"
    assert goal["evidence_summary"] is None

    second_goal = await client.post(
        f"{base}/goals",
        json={"title": "确认后台越权写入", "vuln_class": "越权写", "status": "IN_PROGRESS"},
        headers=headers,
    )
    assert second_goal.status_code == 201, second_goal.text

    patched_goal = await client.patch(
        f"{base}/goals/{goal['id']}",
        json={"status": "ACHIEVED", "evidence_summary": "已复现并归档证据"},
        headers=headers,
    )
    assert patched_goal.status_code == 200, patched_goal.text
    assert patched_goal.json()["data"]["status"] == "ACHIEVED"
    assert patched_goal.json()["data"]["evidence_summary"] == "已复现并归档证据"

    listed = await client.get(f"{base}/goals", headers=headers)
    assert listed.status_code == 200
    assert [item["title"] for item in listed.json()["data"]] == [
        "验证订单接口 SQL 注入",
        "确认后台越权写入",
    ]

    created_constraint = await client.post(
        f"{base}/constraints",
        json={
            "effect": "DENY",
            "category": "quota",
            "content": "同一院校同系统同类型漏洞最多收录 3 个",
        },
        headers=headers,
    )
    assert created_constraint.status_code == 201, created_constraint.text
    constraint = created_constraint.json()["data"]
    assert constraint["effect"] == "DENY"
    assert constraint["category"] == "quota"
    assert constraint["enabled"] is True

    patched_constraint = await client.patch(
        f"{base}/constraints/{constraint['id']}",
        json={"enabled": False, "content": "同一院校同系统同类型漏洞最多收录 2 个"},
        headers=headers,
    )
    assert patched_constraint.status_code == 200, patched_constraint.text
    assert patched_constraint.json()["data"]["enabled"] is False
    assert "2 个" in patched_constraint.json()["data"]["content"]

    listed_constraints = await client.get(f"{base}/constraints", headers=headers)
    assert listed_constraints.status_code == 200
    assert len(listed_constraints.json()["data"]) == 1

    invalid_goal = await client.post(
        f"{base}/goals", json={"title": "x", "vuln_class": "y" * 100}, headers=headers
    )
    assert invalid_goal.status_code == 422
    invalid_constraint = await client.post(
        f"{base}/constraints",
        json={"effect": "MAYBE", "category": "general", "content": "x"},
        headers=headers,
    )
    assert invalid_constraint.status_code == 422

    deleted_goal = await client.delete(f"{base}/goals/{goal['id']}", headers=headers)
    assert deleted_goal.status_code == 200
    assert deleted_goal.json()["data"]["deleted"] is True
    deleted_constraint = await client.delete(
        f"{base}/constraints/{constraint['id']}", headers=headers
    )
    assert deleted_constraint.status_code == 200
    assert (await client.get(f"{base}/goals", headers=headers)).json()["data"] == [
        second_goal.json()["data"]
    ]
    assert (await client.get(f"{base}/constraints", headers=headers)).json()["data"] == []


async def test_scope_rule_crud_hot_syncs_gateway_policy(db_session: Any) -> None:
    hub = RunnerSessionHub()
    connection = await hub.register("runner-scope-hot")
    gateway = HubRunnerGateway(hub, session_factory=get_sessionmaker())
    engine = make_test_engine(ScriptedRouter(), gateway, hub=hub)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        token, _workspace_id, engagement_id = await _create_engagement(
            client,
            "scope-crud@example.com",
            description="仅测试业务系统",
        )
        headers = bearer(token)
        base = f"/api/v1/engagements/{engagement_id}"
        assert (await client.get(f"{base}/scope-rules", headers=headers)).json()["data"] == []

        allow = await client.post(
            f"{base}/scope-rules",
            json={
                "effect": "ALLOW",
                "match_type": "DOMAIN_WILDCARD",
                "pattern": "*.example.edu.cn",
            },
            headers=headers,
        )
        assert allow.status_code == 201, allow.text
        allow_rule = allow.json()["data"]
        first = connection.queue.get_nowait()
        assert first.WhichOneof("payload") == "sync_policy"
        assert [(r.effect, r.pattern) for r in first.sync_policy.scope_rules] == [
            (1, "*.example.edu.cn")
        ]

        deny = await client.post(
            f"{base}/scope-rules",
            json={
                "effect": "DENY",
                "match_type": "DOMAIN_WILDCARD",
                "pattern": ".gov.cn",
                "priority": 50,
            },
            headers=headers,
        )
        assert deny.status_code == 201, deny.text
        deny_rule = deny.json()["data"]
        assert deny_rule["effect"] == "DENY"
        assert deny_rule["pattern"] == "*.gov.cn"
        second = connection.queue.get_nowait()
        assert {(r.effect, r.pattern) for r in second.sync_policy.scope_rules} == {
            (1, "*.example.edu.cn"),
            (2, "*.gov.cn"),
        }

        patched = await client.patch(
            f"{base}/scope-rules/{deny_rule['id']}",
            json={"match_type": "CIDR", "pattern": "10.1.2.3"},
            headers=headers,
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["data"]["pattern"] == "10.1.2.3/32"
        third = connection.queue.get_nowait()
        assert {(r.effect, r.pattern) for r in third.sync_policy.scope_rules} == {
            (1, "*.example.edu.cn"),
            (2, "10.1.2.3/32"),
        }

        bad_regex = await client.post(
            f"{base}/scope-rules",
            json={"effect": "DENY", "match_type": "URL_REGEX", "pattern": "("},
            headers=headers,
        )
        assert bad_regex.status_code == 422, bad_regex.text
        assert connection.queue.empty()

        listed = await client.get(f"{base}/scope-rules", headers=headers)
        assert {item["pattern"] for item in listed.json()["data"]} == {
            "*.example.edu.cn",
            "10.1.2.3/32",
        }

        deleted = await client.delete(
            f"{base}/scope-rules/{deny_rule['id']}", headers=headers
        )
        assert deleted.status_code == 200
        fourth = connection.queue.get_nowait()
        assert [(r.pattern, r.effect) for r in fourth.sync_policy.scope_rules] == [
            ("*.example.edu.cn", 1)
        ]

        await client.delete(f"{base}/scope-rules/{allow_rule['id']}", headers=headers)
        fifth = connection.queue.get_nowait()
        assert list(fifth.sync_policy.scope_rules) == []

    await db_session.commit()
    engagement = await db_session.get(Engagement, uuid.UUID(engagement_id))
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.scope_rules_initialized is True


async def test_planner_first_run_intake_persists_and_injects_structured_rules(
    client: AsyncClient, db_session: Any
) -> None:
    token, _workspace_id, engagement_id = await _create_engagement(
        client,
        "planning-intake@example.com",
        description="通过 FOFA 测绘青果软件所有院校站点，按 9 类漏洞规则筛选挖掘",
        note="禁止测绘企业和医院域名；同一院校同系统同类型漏洞最多收录 3 个",
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "PLANNING_INTAKE",
        {
            "goals": [
                {"title": "测绘青果软件全部院校站点", "vuln_class": None},
                {"title": "按 9 类漏洞规则验证院校站点", "vuln_class": "多类"},
            ],
            "constraints": [
                {
                    "effect": "DENY",
                    "category": "scope",
                    "content": "禁止测绘企业和医院域名",
                },
                {
                    "effect": "DENY",
                    "category": "quota",
                    "content": "同一院校同系统同类型漏洞最多收录 3 个",
                },
            ],
        },
    )
    router.push("STRATEGIST", {"action": "finalize", "summary": "done"})
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(uuid.UUID(engagement_id))

    assert summary.status == "COMPLETED", summary.final_summary
    assert len(router.intake_requests) == 1
    assert router.intake_requests[0].metadata["prompt_role"] == "planning_intake"
    assert router.intake_requests[0].metadata["prompt_version"] == "v1"
    intake_prompt = router.intake_requests[0].messages[0].content
    assert "禁止测绘企业和医院域名" in intake_prompt

    goals = list(
        (
            await db_session.execute(
                select(EngagementGoal).where(
                    EngagementGoal.engagement_id == uuid.UUID(engagement_id)
                )
            )
        )
        .scalars()
        .all()
    )
    constraints = list(
        (
            await db_session.execute(
                select(EngagementConstraint).where(
                    EngagementConstraint.engagement_id == uuid.UUID(engagement_id)
                )
            )
        )
        .scalars()
        .all()
    )
    assert [row.title for row in goals] == [
        "测绘青果软件全部院校站点",
        "按 9 类漏洞规则验证院校站点",
    ]
    assert all(row.status.value == "PENDING" for row in goals)
    assert {(row.effect.value, row.category.value) for row in constraints} == {
        ("DENY", "scope"),
        ("DENY", "quota"),
    }

    intake_node = await db_session.scalar(
        select(CheckpointNode).where(
            CheckpointNode.engagement_id == uuid.UUID(engagement_id),
            CheckpointNode.branch_name == "main",
        )
    )
    assert intake_node is not None
    nodes = (
        (
            await db_session.execute(
                select(CheckpointNode).where(
                    CheckpointNode.engagement_id == uuid.UUID(engagement_id)
                )
            )
        )
        .scalars()
        .all()
    )
    intake_nodes = [
        node for node in nodes if (node.payload or {}).get("planning_intake") is True
    ]
    assert len(intake_nodes) == 1
    payload = intake_nodes[0].payload or {}
    assert payload["summary"] == "已登记 2 条操作约束、2 条最终目标"
    assert len(payload["registered_goals"]) == 2

    strategist_prompt = router.requests_for("STRATEGIST")[0].messages[0].content
    assert "测绘青果软件全部院校站点" in strategist_prompt
    assert '"status": "PENDING"' in strategist_prompt
    assert "禁止测绘企业和医院域名" in strategist_prompt
    assert '"effect": "DENY"' in strategist_prompt
    assert "structured_constraints" in strategist_prompt


async def test_prompts_use_enabled_goals_and_constraints_excluding_disabled(
    client: AsyncClient,
) -> None:
    token, _workspace_id, engagement_id = await _create_engagement(
        client, "planning-prompt@example.com"
    )
    headers = bearer(token)
    base = f"/api/v1/engagements/{engagement_id}"
    created_goal = await client.post(
        f"{base}/goals",
        json={"title": "验证越权读取订单", "vuln_class": "IDOR", "status": "IN_PROGRESS"},
        headers=headers,
    )
    assert created_goal.status_code == 201, created_goal.text
    enabled = await client.post(
        f"{base}/constraints",
        json={"effect": "DENY", "category": "scope", "content": "禁止访问医院域名"},
        headers=headers,
    )
    assert enabled.status_code == 201, enabled.text
    disabled = await client.post(
        f"{base}/constraints",
        json={
            "effect": "ALLOW",
            "category": "general",
            "content": "已停用约束不应注入提示词",
            "enabled": False,
        },
        headers=headers,
    )
    assert disabled.status_code == 201, disabled.text

    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Probe orders", "goal": "IDOR"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/orders/1"},
            "rationale": "probe",
        },
    )
    gateway = FakeGateway()

    async def not_found(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(status_code=404, body="not found", url=call["url"], method="GET")

    gateway.replay_responder = not_found
    orchestrator = _orchestrator(router, gateway)
    summary = await orchestrator.run_engagement(uuid.UUID(engagement_id))
    assert summary.status == "COMPLETED", summary.final_summary
    assert router.intake_requests == []

    strategist_prompt = router.requests_for("STRATEGIST")[0].messages[0].content
    operator_prompt = router.requests_for("OPERATOR")[0].messages[0].content
    for prompt in (strategist_prompt, operator_prompt):
        assert "验证越权读取订单" in prompt
        assert '"status": "IN_PROGRESS"' in prompt
        assert "禁止访问医院域名" in prompt
        assert "已停用约束不应注入提示词" not in prompt
        assert "structured_goals" in prompt
        assert "structured_constraints" in prompt


async def test_intake_fallback_registers_note_as_constraint(
    client: AsyncClient, db_session: Any
) -> None:
    note = "禁止访问医院域名；测试账号 auditor"
    _token, _workspace_id, engagement_id = await _create_engagement(
        client,
        "planning-fallback@example.com",
        description="测试 https://target.example",
        note=note,
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push("STRATEGIST", {"action": "finalize", "summary": "done"})
    orchestrator = _orchestrator(router, FakeGateway())

    summary = await orchestrator.run_engagement(uuid.UUID(engagement_id))

    assert summary.status == "COMPLETED", summary.final_summary
    constraint = await db_session.scalar(
        select(EngagementConstraint).where(
            EngagementConstraint.engagement_id == uuid.UUID(engagement_id)
        )
    )
    assert constraint is not None
    assert constraint.content == note
    assert constraint.effect.value == "DENY"
    strategist_prompt = router.requests_for("STRATEGIST")[0].messages[0].content
    assert note in strategist_prompt
