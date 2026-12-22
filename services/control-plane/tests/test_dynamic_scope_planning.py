"""Phase 2 tests: auto scope expansion and plan revision wake-up."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.domain.enums import (
    CheckpointNodeType,
    EngagementStatus,
    ExplorationBranchSource,
    ScopeMatchType,
    ScopeRuleEffect,
    ScopeRuleSource,
)
from app.domain.models.asset import Asset, ScopeRule
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.domain.services.planning_service import load_pending_plan_revisions
from app.domain.services.scope_service import auto_expand_scope_hosts
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import ToolOutcome
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_workspace, register


class HostDiscoveringGateway(FakeGateway):
    """FakeGateway whose execute_tool returns a host-discovery stdout payload."""

    def __init__(self, stdout: str) -> None:
        super().__init__()
        self.stdout = stdout

    async def execute_tool(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        tool_name: str,
        arguments_json: str = "",
        timeout_seconds: float = 120.0,
    ) -> ToolOutcome:
        self.tool_calls.append(
            {
                "engagement_id": engagement_id,
                "checkpoint_node_id": checkpoint_node_id,
                "tool_name": tool_name,
                "arguments_json": arguments_json,
                "timeout_seconds": timeout_seconds,
            }
        )
        return ToolOutcome(
            status="TASK_STATUS_SUCCEEDED",
            exit_code=0,
            result_json=json.dumps({"stdout": self.stdout}, ensure_ascii=False),
        )


def _orchestrator(router: Any, gateway: Any) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(),
    )


async def _setup(
    client: AsyncClient,
    email: str,
    *,
    description: str = "测绘青果软件所有院校站点",
    note: str | None = "禁止测绘企业和医院域名",
    auto_expand: bool = True,
) -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Dynamic Scope WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "动态测绘任务",
            "description": description,
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": {
                "auto_expand_scope": auto_expand,
                "note": note,
                "max_concurrency": 1,
            },
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, response.json()["data"]["id"]


async def test_auto_expand_adds_hosts_and_hot_syncs_gateway(client: AsyncClient) -> None:
    token, engagement_id = await _setup(client, "auto-expand@example.com")
    headers = bearer(token)
    deny = await client.post(
        f"/api/v1/engagements/{engagement_id}/scope-rules",
        json={
            "effect": "DENY",
            "match_type": "DOMAIN_WILDCARD",
            "pattern": "*.gov.cn",
        },
        headers=headers,
    )
    assert deny.status_code == 201, deny.text

    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Call FOFA search tool", "goal": "测绘院校站点"},
        {"action": "finalize", "summary": "测绘完成"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "execute_tool",
            "arguments": {
                "tool_name": "curl",
                "arguments_json": '["-sS","https://fofa.example/api"]',
            },
            "rationale": "discover school hosts",
        },
    )
    router.push("VERIFIER", {"confirmed": False, "confidence": 0.1})
    gateway = HostDiscoveringGateway(
        "admin.ywicc.edu.cn\n"
        "hospital.ywicc.edu.cn\n"
        "www.gov.cn\n"
        "10.2.3.4\n"
    )
    orchestrator = _orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(uuid.UUID(engagement_id))

    assert summary.status == "COMPLETED", summary.final_summary
    assert str(engagement_id) in gateway.sync_policy_calls

    async with get_sessionmaker()() as session:
        rules = list(
            (
                await session.execute(
                    select(ScopeRule)
                    .where(ScopeRule.engagement_id == uuid.UUID(engagement_id))
                    .order_by(ScopeRule.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        allow_rules = {
            (rule.pattern, rule.match_type, rule.source)
            for rule in rules
            if rule.rule_effect is ScopeRuleEffect.ALLOW
        }
        assert (
            "admin.ywicc.edu.cn",
            ScopeMatchType.DOMAIN_WILDCARD,
            ScopeRuleSource.AUTO,
        ) in allow_rules
        assert ("10.2.3.4/32", ScopeMatchType.CIDR, ScopeRuleSource.AUTO) in allow_rules
        assert all("hospital" not in pattern for pattern, _, _ in allow_rules)
        assert all("gov.cn" not in pattern for pattern, _, _ in allow_rules)
        assert any(
            rule.rule_effect is ScopeRuleEffect.DENY and rule.pattern == "*.gov.cn"
            for rule in rules
        )

        engagement = await session.get(Engagement, uuid.UUID(engagement_id))
        assert engagement is not None
        domain_assets = list(
            (
                await session.execute(
                    select(Asset).where(Asset.workspace_id == engagement.workspace_id)
                )
            )
            .scalars()
            .all()
        )
        identifiers = {asset.identifier for asset in domain_assets}
        assert {"admin.ywicc.edu.cn", "10.2.3.4"} <= identifiers
        assert "hospital.ywicc.edu.cn" not in identifiers
        assert "www.gov.cn" not in identifiers


async def test_auto_expand_deny_scope_rule_rejects_gov_host(
    client: AsyncClient, db_session: Any
) -> None:
    token, engagement_id = await _setup(
        client, "auto-expand-deny@example.com", note=None
    )
    denied = await client.post(
        f"/api/v1/engagements/{engagement_id}/scope-rules",
        json={"effect": "DENY", "match_type": "DOMAIN_WILDCARD", "pattern": ".gov.cn"},
        headers=bearer(token),
    )
    assert denied.status_code == 201, denied.text
    engagement = await db_session.get(Engagement, uuid.UUID(engagement_id))
    assert engagement is not None

    expanded = await auto_expand_scope_hosts(
        db_session,
        engagement,
        ["www.gov.cn", "ok.example.edu.cn"],
    )
    await db_session.commit()

    assert expanded.blocked == {"www.gov.cn": "DENY_SCOPE_RULE"}
    assert expanded.added_hosts == ["ok.example.edu.cn"]
    assert expanded.added_rules[0].source is ScopeRuleSource.AUTO
    assert expanded.added_asset_ids


async def test_completed_goal_create_wakes_and_dispatches_planner_wave(
    client: AsyncClient,
) -> None:
    token, workspace_id = await _make_workspace_and_engagement(client, "goal-wake@example.com")
    router = ScriptedRouter(usage_tokens=5)
    router.push("STRATEGIST", {"action": "finalize", "summary": "initial done"})
    router.push(
        "STRATEGIST",
        {
            "action": "dispatch",
            "summary": "围绕新增目标派发验证方向",
            "branches": [
                {"title": "验证新增目标", "objective": "验证新增目标对应的攻击面"},
            ],
        },
        {"action": "finalize", "summary": "新增目标方向完成", "blocked_reason": "已完成基线"},
        {"action": "finalize", "summary": "复盘收敛：新增目标已覆盖"},
    )
    gateway = FakeGateway()
    engine = make_test_engine(router, gateway)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as api:
        created = await api.post(
            f"/api/v1/workspaces/{workspace_id}/engagements",
            json={
                "name": "自动唤醒任务",
                "description": "测试 https://target.example",
                "operation_mode": "ACTIVE_VERIFY",
                "safety_policy": {"max_concurrency": 1},
            },
            headers=bearer(token),
        )
        assert created.status_code == 201, created.text
        engagement_id = created.json()["data"]["id"]
        initial = await engine.start_engagement(uuid.UUID(engagement_id))
        assert initial.status == "COMPLETED", initial.final_summary

        added = await api.post(
            f"/api/v1/engagements/{engagement_id}/goals",
            json={"title": "新增目标：验证新增后台接口", "vuln_class": "越权写"},
            headers=bearer(token),
        )
        assert added.status_code == 201, added.text
        goal_id = added.json()["data"]["id"]

        await _wait_for(
            lambda: _branch_exists(uuid.UUID(engagement_id), "验证新增目标"),
            timeout=5.0,
        )
        # allow the wake review loop to finish cleanly
        await _wait_for(
            lambda: _engagement_status(uuid.UUID(engagement_id), EngagementStatus.COMPLETED),
            timeout=5.0,
        )

    async with get_sessionmaker()() as session:
        revision = await session.scalar(
            select(CheckpointNode).where(
                CheckpointNode.engagement_id == uuid.UUID(engagement_id),
                CheckpointNode.node_type == CheckpointNodeType.PLAN_REVISION,
            )
        )
        assert revision is not None
        revision_payload = revision.payload or {}
        assert revision_payload["plan_revision"] is True
        assert revision_payload["revision_type"] == "goal.created"
        assert "新增后台接口" in revision_payload["summary"]

        audit = await session.scalar(
            select(AuditLog).where(
                AuditLog.resource_id == str(goal_id),
                AuditLog.action == "engagement.goal.created",
            )
        )
        assert audit is not None
        revision_audit = await session.scalar(
            select(AuditLog).where(
                AuditLog.workspace_id == audit.workspace_id,
                AuditLog.action == "engagement.plan_revision",
            )
        )
        assert revision_audit is not None

        branches = list(
            (
                await session.execute(
                    select(ExplorationBranch).where(
                        ExplorationBranch.engagement_id == uuid.UUID(engagement_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert [branch.title for branch in branches] == ["验证新增目标"]
        assert branches[0].source is ExplorationBranchSource.AUTO
        assert branches[0].wave == 2
        assert all(not branch.branch_name.startswith("cmd-") for branch in branches)

        reviews = [
            node
            for node in (
                (
                    await session.execute(
                        select(CheckpointNode).where(
                            CheckpointNode.engagement_id == uuid.UUID(engagement_id),
                            CheckpointNode.node_type == CheckpointNodeType.PLAN,
                        )
                    )
                )
                .scalars()
                .all()
            )
            if (node.payload or {}).get("wave_review") is True
        ]
        assert reviews
        assert any((node.payload or {}).get("revisions_applied", 0) >= 1 for node in reviews)

    strategist_prompts = [req.messages[0].content for req in router.requests_for("STRATEGIST")]
    assert len(strategist_prompts) >= 2
    review_prompt = strategist_prompts[1]
    assert "最高优先级：规划修订" in review_prompt
    assert "新增目标：" in review_prompt
    assert "新增目标：验证新增后台接口" in review_prompt


async def test_paused_constraint_enable_wakes_and_reviews(
    client: AsyncClient,
) -> None:
    token, workspace_id = await _make_workspace_and_engagement(
        client, "constraint-wake@example.com"
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push("STRATEGIST", {"action": "finalize", "summary": "initial done"})
    router.push(
        "STRATEGIST",
        {"action": "finalize", "summary": "约束修订复盘完成，无新增方向"},
    )
    engine = make_test_engine(router, FakeGateway())
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as api:
        created = await api.post(
            f"/api/v1/workspaces/{workspace_id}/engagements",
            json={
                "name": "暂停唤醒任务",
                "description": "测试 https://target.example",
                "operation_mode": "ACTIVE_VERIFY",
                "safety_policy": {"max_concurrency": 1},
            },
            headers=bearer(token),
        )
        assert created.status_code == 201, created.text
        engagement_id = uuid.UUID(created.json()["data"]["id"])
        initial = await engine.start_engagement(engagement_id)
        assert initial.status == "COMPLETED"

        # Simulate a paused task.
        async with get_sessionmaker()() as session:
            engagement = await session.get(Engagement, engagement_id)
            assert engagement is not None
            engagement.status = EngagementStatus.PAUSED
            engagement.terminal_reason = "USER_PAUSED"
            await session.commit()

        created_constraint = await api.post(
            f"/api/v1/engagements/{engagement_id}/constraints",
            json={
                "effect": "DENY",
                "category": "scope",
                "content": "禁止测绘医院域名",
                "enabled": False,
            },
            headers=bearer(token),
        )
        assert created_constraint.status_code == 201, created_constraint.text
        constraint_id = created_constraint.json()["data"]["id"]

        async with get_sessionmaker()() as session:
            engagement = await session.get(Engagement, engagement_id)
            assert engagement is not None
            assert engagement.status is EngagementStatus.PAUSED

        enabled = await api.patch(
            f"/api/v1/engagements/{engagement_id}/constraints/{constraint_id}",
            json={"enabled": True},
            headers=bearer(token),
        )
        assert enabled.status_code == 200, enabled.text
        await _wait_for(
            lambda: _engagement_status(engagement_id, EngagementStatus.COMPLETED),
            timeout=5.0,
        )
        await _wait_for(
            lambda: _has_review_after(engagement_id),
            timeout=5.0,
        )

    prompts = [req.messages[0].content for req in router.requests_for("STRATEGIST")]
    assert len(prompts) == 2
    assert "启用约束" in prompts[1]
    assert "禁止测绘医院域名" in prompts[1]


async def test_running_goal_change_writes_revision_without_wake(
    client: AsyncClient, db_session: Any
) -> None:
    token, engagement_id = await _setup(client, "running-revision@example.com")
    engagement = await db_session.get(Engagement, uuid.UUID(engagement_id))
    assert engagement is not None
    engagement.status = EngagementStatus.RUNNING
    await db_session.commit()

    added = await client.post(
        f"/api/v1/engagements/{engagement_id}/goals",
        json={"title": "运行中新增目标"},
        headers=bearer(token),
    )
    assert added.status_code == 201, added.text
    async with get_sessionmaker()() as session:
        refreshed = await session.get(Engagement, uuid.UUID(engagement_id))
        assert refreshed is not None
        assert refreshed.status is EngagementStatus.RUNNING
        node = await session.scalar(
            select(CheckpointNode).where(
                CheckpointNode.engagement_id == uuid.UUID(engagement_id),
                CheckpointNode.node_type == CheckpointNodeType.PLAN_REVISION,
            )
        )
        assert node is not None
        pending = await load_pending_plan_revisions(session, uuid.UUID(engagement_id))
        assert any(item.get("summary") == "新增目标：运行中新增目标" for item in pending)


async def _make_workspace_and_engagement(
    client: AsyncClient, email: str
) -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Wake WS")
    return token, workspace["id"]


async def _wait_for(predicate: Any, *, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met before timeout")


async def _branch_exists(engagement_id: uuid.UUID, title: str) -> bool:
    async with get_sessionmaker()() as session:
        row = await session.scalar(
            select(ExplorationBranch.id).where(
                ExplorationBranch.engagement_id == engagement_id,
                ExplorationBranch.title == title,
            )
        )
        return row is not None


async def _engagement_status(
    engagement_id: uuid.UUID, status: EngagementStatus
) -> bool:
    async with get_sessionmaker()() as session:
        row = await session.scalar(
            select(Engagement.status).where(Engagement.id == engagement_id)
        )
        return row is status


async def _has_review_after(engagement_id: uuid.UUID) -> bool:
    async with get_sessionmaker()() as session:
        nodes = (
            (
                await session.execute(
                    select(CheckpointNode).where(
                        CheckpointNode.engagement_id == engagement_id,
                        CheckpointNode.node_type == CheckpointNodeType.PLAN,
                    )
                )
            )
            .scalars()
            .all()
        )
        return any((node.payload or {}).get("wave_review") is True for node in nodes)
