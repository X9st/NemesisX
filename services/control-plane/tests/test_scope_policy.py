"""Tests for auto-derived scope rules, gateway policy sync and observation feedback."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import delete, select

from app.domain.models.asset import ScopeRule
from app.domain.models.engagement import Engagement
from app.domain.services.scope_service import derive_scope_rules
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import HubRunnerGateway
from app.engine.tools import build_default_tool_registry
from app.gen.runner.v1 import runner_pb2
from app.infra.db import get_sessionmaker
from app.infra.runner_hub import RunnerSessionHub
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


def test_derive_scope_rules_extracts_urls_domains_and_ips() -> None:
    specs = derive_scope_rules(
        "测试 https://cggl.example.edu.cn/login 与 http://10.1.2.3:8080/a，"
        "同域 shop.example.edu.cn；忽略邮箱 user@example.com 和重复 cggl.example.edu.cn"
    )
    patterns = {(spec.match_type.value, spec.pattern) for spec in specs}
    assert ("DOMAIN_WILDCARD", "cggl.example.edu.cn") in patterns
    assert ("DOMAIN_WILDCARD", "*.cggl.example.edu.cn") in patterns
    assert ("DOMAIN_WILDCARD", "shop.example.edu.cn") in patterns
    assert ("CIDR", "10.1.2.3/32") in patterns
    assert not any(pattern.endswith("example.com") for _, pattern in patterns)
    assert derive_scope_rules("no targets here") == []


async def test_engagement_creation_and_policy_sync_push_scope_rules(
    client: AsyncClient, db_session: Any
) -> None:
    token, _ = await register(client, "scope-owner@example.com")
    workspace = await create_workspace(client, token, "Scope WS")
    created = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "Scoped Engagement",
            "description": "深度测试 https://cggl.example.edu.cn 站点",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": {"max_qps": 3.5},
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    engagement_id = uuid.UUID(created.json()["data"]["id"])
    rules = list(
        (
            await db_session.execute(
                select(ScopeRule).where(ScopeRule.engagement_id == engagement_id)
            )
        )
        .scalars()
        .all()
    )
    assert {rule.pattern for rule in rules} == {
        "cggl.example.edu.cn",
        "*.cggl.example.edu.cn",
    }
    assert all(rule.rule_effect.value == "ALLOW" for rule in rules)
    assert all(rule.match_type.value == "DOMAIN_WILDCARD" for rule in rules)

    hub = RunnerSessionHub()
    await hub.register("runner-scope")
    gateway = HubRunnerGateway(hub, session_factory=get_sessionmaker())
    await gateway.sync_engagement_policy(
        engagement_id=str(engagement_id), runner_id="runner-scope"
    )
    connection = hub._connections["runner-scope"]  # noqa: SLF001 - test inspects queue
    command = connection.queue.get_nowait()
    assert command.WhichOneof("payload") == "sync_policy"
    policy = command.sync_policy
    assert policy.engagement_id == str(engagement_id)
    assert policy.operation_mode == runner_pb2.OPERATION_MODE_ACTIVE_VERIFY
    assert {rule.pattern for rule in policy.scope_rules} == {
        "cggl.example.edu.cn",
        "*.cggl.example.edu.cn",
    }
    assert policy.safety_policy.max_qps == 3.5
    assert policy.policy_version > 0

    # Existing engagements missing scope rules are healed on the next sync
    # only before scope rules were initialized/managed.
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    engagement.scope_rules_initialized = False
    await db_session.execute(delete(ScopeRule).where(ScopeRule.engagement_id == engagement_id))
    await db_session.commit()
    await gateway.sync_engagement_policy(
        engagement_id=str(engagement_id), runner_id="runner-scope"
    )
    second = connection.queue.get_nowait()
    assert second.WhichOneof("payload") == "sync_policy"
    assert {rule.pattern for rule in second.sync_policy.scope_rules} == {
        "cggl.example.edu.cn",
        "*.cggl.example.edu.cn",
    }


async def test_orchestrator_injects_tool_observations_into_next_planning(
    client: AsyncClient,
) -> None:
    token, _ = await register(client, "obs-owner@example.com")
    workspace = await create_workspace(client, token, "Obs WS")
    engagement = (
        await client.post(
            f"/api/v1/workspaces/{workspace['id']}/engagements",
            json={
                "name": "Observation Feedback",
                "description": "Test https://shop.example.com",
                "operation_mode": "ACTIVE_VERIFY",
                "skill_ids": [],
                "mcp_server_ids": [],
                "custom_tool_ids": [],
            },
            headers=bearer(token),
        )
    ).json()["data"]
    router = ScriptedRouter()
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Fetch homepage", "goal": "recon"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {"tool": "replay_http", "arguments": {"method": "GET", "url": "https://shop.example.com/"}},
    )
    router.push("VERIFIER", {"confirmed": False, "severity": "LOW", "confidence": 0.1})
    orchestrator = Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=FakeGateway(),
        embedder=HashEmbedder(),
        config=OrchestratorConfig(),
    )
    summary = await orchestrator.run_engagement(uuid.UUID(engagement["id"]))
    assert summary.status == "COMPLETED", summary.final_summary
    strategist_calls = router.requests_for("STRATEGIST")
    assert len(strategist_calls) == 2
    second_prompt = strategist_calls[1].messages[0].content
    assert "Recent tool observations" in second_prompt
    assert "replay_http" in second_prompt
    assert "status=200" in second_prompt
    assert "owner_phone" in second_prompt
