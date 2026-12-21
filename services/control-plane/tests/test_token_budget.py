"""Unlimited (0) token budget behaviour for the orchestrator."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import EngagementStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.finding import Finding
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


def _full_flow_router(*, usage_tokens: int) -> ScriptedRouter:
    router = ScriptedRouter(usage_tokens=usage_tokens)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Fetch victim order detail", "goal": "Confirm IDOR"},
        {"action": "finalize", "summary": "Confirmed IDOR and compiled a playbook"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {
                "method": "GET",
                "url": "http://127.0.0.1:8000/api/v1/orders/10086",
                "headers": {"Accept": "application/json"},
            },
            "rationale": "probe order detail endpoint",
        },
    )
    router.push(
        "VERIFIER",
        {
            "confirmed": True,
            "title": "Order detail IDOR leaks owner phone",
            "vuln_class": "IDOR",
            "severity": "HIGH",
            "cvss_score": 8.1,
            "description_md": "GET http://127.0.0.1:8000/api/v1/orders/10086 leaked owner phone",
            "remediation_md": "Enforce object ownership checks",
            "confidence": 0.95,
            "assertions": {"jsonpath_exists": "$.data.owner_phone"},
        },
    )
    return router


async def test_token_budget_zero_means_unlimited(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    token, _ = await register(client, "budget-zero@example.com")
    workspace = await create_workspace(client, token, "Budget WS")
    created = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "Unlimited budget",
            "description": "Find IDOR on order details",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": {"token_budget": 0, "max_steps": 10},
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    engagement_id = uuid.UUID(created.json()["data"]["id"])

    router = _full_flow_router(usage_tokens=500)  # 1000 tokens per LLM call, 4000 total
    gateway = FakeGateway()
    orchestrator = Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        # A configured default budget must be ignored when token_budget=0.
        config=OrchestratorConfig(max_tokens=100),
    )

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason is None
    assert [request.role for request in router.requests] == [
        "STRATEGIST",
        "OPERATOR",
        "VERIFIER",
        "STRATEGIST",
    ]
    assert len(gateway.replay_calls) == 1
    findings: list[Any] = list((await db_session.execute(select(Finding))).scalars().all())
    assert len(findings) == 1
    nodes: list[Any] = list(
        (await db_session.execute(select(CheckpointNode))).scalars().all()
    )
    assert not any((node.payload or {}).get("reason") == "TOKEN_BUDGET_EXCEEDED" for node in nodes)

    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED
    assert engagement.terminal_reason is None
