"""Tests for the multi-agent DAG orchestrator: flow, fork, brakes, budgets, RAG."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CheckpointNodeType, EngagementStatus, FindingStatus
from app.domain.models.asset import Asset
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.domain.models.memory import ExperienceMemory
from app.engine.fork_service import create_fork_checkpoint
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import ReplayOutcome
from app.engine.state import CheckpointStateSnapshot
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


def _build_orchestrator(router: Any, gateway: Any, **config_kwargs: Any) -> Orchestrator:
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
    mode: str = "ACTIVE_VERIFY",
    safety_policy: dict[str, Any] | None = None,
    name: str = "IDOR Assessment",
    description: str = "Find IDOR on order details",
) -> tuple[uuid.UUID, uuid.UUID]:
    token, _ = await register(client, "orch-owner@example.com")
    workspace = await create_workspace(client, token, "Orch WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": name,
            "description": description,
            "operation_mode": mode,
            "safety_policy": safety_policy or {},
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(workspace["id"]), uuid.UUID(response.json()["data"]["id"])


def _full_flow_router(*, usage_tokens=5, headers=None) -> ScriptedRouter:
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
                "headers": headers or {"Accept": "application/json"},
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


async def _all(model: type[Any]) -> list[Any]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(model))).scalars().all())


async def test_full_flow_creates_checkpoints_finding_playbook_and_memory(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    workspace_id, engagement_id = await _create_engagement(client)
    router = _full_flow_router()
    gateway = FakeGateway()
    orchestrator = _build_orchestrator(router, gateway)
    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason is None
    assert summary.steps_executed == 1
    assert summary.findings_confirmed == 1
    assert summary.final_summary == "Confirmed IDOR and compiled a playbook"

    assert len(gateway.replay_calls) == 1
    replay = gateway.replay_calls[0]
    assert replay["method"] == "GET"
    assert replay["url"].endswith("/api/v1/orders/10086")
    assert replay["checkpoint_node_id"] is not None
    assert len(gateway.playbook_calls) == 1
    assert gateway.playbook_calls[0]["variables"]["target.base_url"] == "http://127.0.0.1:8000"

    roles = [request.role for request in router.requests]
    assert roles == ["STRATEGIST", "OPERATOR", "VERIFIER", "STRATEGIST"]
    strategist_request = router.requests_for("STRATEGIST")[0]
    assert strategist_request.metadata["prompt_role"] == "strategist"
    assert strategist_request.metadata["prompt_version"] == "v5"
    assert "Fetch victim order detail" in router.requests_for("OPERATOR")[0].messages[0].content
    assert "13800000000" in router.requests_for("VERIFIER")[0].messages[0].content

    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED
    assert engagement.terminal_reason is None
    assert engagement.token_usage["total_tokens"] > 0

    nodes = (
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
    node_types = [node.node_type for node in nodes]
    assert node_types == [
        CheckpointNodeType.PLAN, CheckpointNodeType.PLAN,
        CheckpointNodeType.TOOL_CALL, CheckpointNodeType.FINDING_DISCOVERY,
        CheckpointNodeType.PLAN,
    ]
    assert (nodes[1].payload or {}).get("planning_intake") is True
    assert all(node.branch_name == "main" for node in nodes)
    # Every node carries a valid CheckpointStateSnapshot.
    for node in nodes:
        snapshot = CheckpointStateSnapshot.model_validate(node.state_snapshot)
        assert snapshot.schema_version == "1.0"
    tool_payload = nodes[2].payload or {}
    assert tool_payload["tool"] == "replay_http"
    assert tool_payload["result"]["status_code"] == 200
    assert len(tool_payload["action_hash"]) == 64
    final_snapshot = CheckpointStateSnapshot.model_validate(nodes[-1].state_snapshot)
    assert final_snapshot.step_count == 1
    assert final_snapshot.branch_token_usage > 0
    assert len(final_snapshot.attempted_action_hashes) == 1
    assert len(final_snapshot.discovered_endpoint_ids) == 1

    findings = await _all(Finding)
    assert len(findings) == 1
    finding = findings[0]
    assert finding.workspace_id == workspace_id
    assert finding.status is FindingStatus.CONFIRMED
    assert finding.vuln_class == "IDOR"
    assert finding.severity.value == "HIGH"
    assert finding.cvss_score == 8.1
    assert finding.status.value == "CONFIRMED"

    capsules = await _all(EvidenceCapsule)
    assert len(capsules) == 1
    req_meta = (capsules[0].summary_meta or {})["request"]
    assert req_meta["url"] == "http://127.0.0.1:8000/api/v1/orders/10086"
    assert (capsules[0].summary_meta or {})["assertions"]["jsonpath_exists"] == "$.data.owner_phone"

    playbooks = await _all(Playbook)
    assert len(playbooks) == 1
    assert playbooks[0].is_verified is True
    retests = await _all(RetestRun)
    assert len(retests) == 1 and retests[0].token_cost == 0

    memories = await _all(ExperienceMemory)
    assert len(memories) == 1
    assert memories[0].vuln_class == "IDOR"
    assert "127.0.0.1" not in memories[0].obstacle_summary
    assert "127.0.0.1" not in memories[0].bypass_strategy_md

    assets = await _all(Asset)
    assert len(assets) == 1
    assert assets[0].identifier == "http://127.0.0.1:8000"
    assert assets[0].source.value == "DISCOVERED"


async def test_experience_rag_is_retrieved_and_injected_into_strategist_prompt(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    workspace_id, engagement_id = await _create_engagement(client)
    query_text = "Engagement IDOR Assessment initialized Find IDOR on order details"
    embedder = HashEmbedder()
    memory = ExperienceMemory(
        workspace_id=workspace_id,
        tech_fingerprints=[],
        vuln_class="IDOR",
        obstacle_summary="Historical IDOR on order detail leaked owner phone",
        bypass_strategy_md="Replay GET /orders/{id} with another session token",
        embedding=embedder.embed(query_text),
        confidence_score=0.9,
        usage_count=0,
    )
    db_session.add(memory)
    await db_session.commit()
    memory_id = memory.id

    router = ScriptedRouter(usage_tokens=5)
    router.push("STRATEGIST", {"action": "finalize", "summary": "done"})
    gateway = FakeGateway()
    orchestrator = _build_orchestrator(router, gateway)
    summary = await orchestrator.run_engagement(engagement_id)
    assert summary.status == "COMPLETED"

    prompt = router.requests_for("STRATEGIST")[0].messages[0].content
    assert "Historical IDOR on order detail leaked owner phone" in prompt
    assert "Replay GET /orders/{id} with another session token" in prompt
    assert "reference only" in prompt

    async with get_sessionmaker()() as session:
        refreshed = await session.get(ExperienceMemory, memory_id)
        assert refreshed is not None
        assert refreshed.usage_count == 1


async def test_fork_parallel_branches_dedupe_assets_and_findings(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    workspace_id, engagement_id = await _create_engagement(client)
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    root_snapshot = CheckpointStateSnapshot(
        active_goals=["Find IDOR on order details"],
        working_memory_summary="Engagement IDOR Assessment initialized",
    )
    root = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot=root_snapshot.model_dump(mode="json"),
        payload={"root": True},
    )
    db_session.add(root)
    await db_session.flush()

    fork_a = await create_fork_checkpoint(
        db_session,
        engagement=engagement,
        checkpoint_id=root.id,
        branch_name="branch-a",
        instruction_override="Use injected X-User-Id header to fetch order 10086",
        injected_headers={"X-User-Id": "10086"},
    )
    fork_b = await create_fork_checkpoint(
        db_session,
        engagement=engagement,
        checkpoint_id=root.id,
        branch_name="branch-b",
        instruction_override="Use injected X-User-Id header to fetch order 10086",
        injected_headers={"X-User-Id": "10087"},
    )
    await db_session.commit()

    assert fork_a.node_type is CheckpointNodeType.HUMAN_INTERVENTION
    assert fork_a.parent_id == root.id
    fork_snapshot = CheckpointStateSnapshot.model_validate(fork_a.state_snapshot)
    assert fork_snapshot.auth_context == {"X-User-Id": "10086"}
    assert "Use injected X-User-Id header" in fork_snapshot.working_memory_summary
    assert (fork_a.payload or {})["instruction_override"] == (
        "Use injected X-User-Id header to fetch order 10086"
    )
    assert (fork_a.payload or {})["injected_header_keys"] == ["X-User-Id"]

    router_a = _full_flow_router()
    router_b = _full_flow_router(headers={"Accept": "application/json", "X-User-Id": "10087"})
    gateway_a, gateway_b = FakeGateway(), FakeGateway()
    orch_a = _build_orchestrator(router_a, gateway_a)
    orch_b = _build_orchestrator(router_b, gateway_b)

    summary_a, summary_b = await asyncio.gather(
        orch_a.run_branch(
            engagement_id,
            start_checkpoint_id=fork_a.id,
            branch_name="branch-a",
            instruction_override="Use injected X-User-Id header to fetch order 10086",
        ),
        orch_b.run_branch(
            engagement_id,
            start_checkpoint_id=fork_b.id,
            branch_name="branch-b",
            instruction_override="Use injected X-User-Id header to fetch order 10086",
        ),
    )
    assert summary_a.status == "COMPLETED" and summary_b.status == "COMPLETED"
    assert summary_a.branch_name == "branch-a" and summary_b.branch_name == "branch-b"
    assert len(gateway_a.replay_calls) == 1 and len(gateway_b.replay_calls) == 1
    assert "Use injected X-User-Id header" in (
        router_a.requests_for("STRATEGIST")[0].messages[0].content
    )

    # Concurrent branches wrote the same endpoint twice but UPSERT kept one row.
    assets = await _all(Asset)
    assert len(assets) == 1
    assert assets[0].workspace_id == workspace_id
    findings = await _all(Finding)
    assert len(findings) == 1
    assert findings[0].status is FindingStatus.CONFIRMED
    playbooks = await _all(Playbook)
    assert len(playbooks) == 1
    memories = await _all(ExperienceMemory)
    assert len(memories) >= 1
    assert all(memory.workspace_id == workspace_id for memory in memories)

    nodes = await _all(CheckpointNode)
    branches = {node.branch_name for node in nodes}
    assert {"main", "branch-a", "branch-b"} <= branches
    branch_a_findings = [
        node
        for node in nodes
        if node.branch_name == "branch-a" and node.node_type is CheckpointNodeType.FINDING_DISCOVERY
    ]
    branch_b_findings = [
        node
        for node in nodes
        if node.branch_name == "branch-b" and node.node_type is CheckpointNodeType.FINDING_DISCOVERY
    ]
    assert len(branch_a_findings) == 1 and len(branch_b_findings) == 1
    assert branch_a_findings[0].payload["finding_id"] == branch_b_findings[0].payload["finding_id"]


async def test_repeated_action_loop_brake_marks_stalled(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, engagement_id = await _create_engagement(client, safety_policy={"max_steps": 10})
    router = ScriptedRouter(usage_tokens=5)
    router.set_default(
        "STRATEGIST", {"action": "assign", "task": "retry same probe", "goal": "IDOR"}
    )
    router.set_default(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "http://127.0.0.1:8000/api/v1/orders/10086"},
            "rationale": "same call",
        },
    )
    gateway = FakeGateway()

    async def blocked(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(
            status_code=403,
            blocked=True,
            block_reason="READ_ONLY_BLOCKED",
            body="blocked",
            url=call["url"],
            method="GET",
        )

    gateway.replay_responder = blocked
    orchestrator = _build_orchestrator(router, gateway, repeated_action_limit=3)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "STALLED"
    assert summary.terminal_reason == "STALLED"
    assert summary.steps_executed == 3
    # Only the first request reaches the runner; later identical requests are intercepted.
    assert len(gateway.replay_calls) == 1
    assert router.requests_for("STRATEGIST")
    assert len(router.requests_for("OPERATOR")) == 3

    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.PAUSED
    assert engagement.terminal_reason == "STALLED"
    nodes = await _all(CheckpointNode)
    tool_nodes = [node for node in nodes if node.node_type is CheckpointNodeType.TOOL_CALL]
    assert len(tool_nodes) == 3
    duplicate_error = "该请求已执行过，请转向新的路径或 JS 文件分析"
    assert [(n.payload or {})["result"]["error"] for n in tool_nodes[1:]] == [duplicate_error] * 2
    last = nodes[-1]
    assert (last.payload or {})["stalled"] is True and (last.payload or {})["repeat_count"] == 3
    memory = (last.state_snapshot or {}).get("working_memory_summary") or ""
    assert duplicate_error in memory


async def test_token_budget_wrapup(client: AsyncClient, db_session: AsyncSession) -> None:
    _, engagement_id = await _create_engagement(
        client, safety_policy={"max_tokens": 15, "max_steps": 20}
    )
    router = _full_flow_router(usage_tokens=5)  # 10 tokens per LLM call
    gateway = FakeGateway()
    orchestrator = _build_orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason == "TOKEN_BUDGET_EXCEEDED"
    # strategist (10) + operator (10) >= 15: graceful wrap-up before tool execution.
    assert [request.role for request in router.requests] == ["STRATEGIST", "OPERATOR"]
    assert len(gateway.replay_calls) == 0

    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.COMPLETED
    assert engagement.terminal_reason == "TOKEN_BUDGET_EXCEEDED"
    nodes = await _all(CheckpointNode)
    wrapup = nodes[-1]
    assert wrapup.node_type is CheckpointNodeType.COMPACTION
    assert (wrapup.payload or {})["wrapup"] is True
    assert (wrapup.payload or {})["reason"] == "TOKEN_BUDGET_EXCEEDED"


async def test_max_steps_wrapup(client: AsyncClient, db_session: AsyncSession) -> None:
    _, engagement_id = await _create_engagement(
        client, safety_policy={"max_steps": 1, "max_tokens": 100000}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.set_default("STRATEGIST", {"action": "assign", "task": "probe", "goal": "IDOR"})
    router.set_default(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "http://127.0.0.1:8000/health"},
            "rationale": "probe",
        },
    )
    router.set_default("VERIFIER", {"confirmed": False, "confidence": 0.1})
    gateway = FakeGateway()
    orchestrator = _build_orchestrator(router, gateway)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.terminal_reason == "MAX_STEPS_EXCEEDED"
    assert summary.steps_executed == 1
    assert len(router.requests_for("STRATEGIST")) == 1
    assert len(gateway.replay_calls) == 1
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.terminal_reason == "MAX_STEPS_EXCEEDED"


async def test_compactor_triggers_at_seventy_percent_context_window(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, engagement_id = await _create_engagement(
        client,
        safety_policy={"context_window_tokens": 45, "max_steps": 5, "max_tokens": 100000},
    )
    router = ScriptedRouter(usage_tokens=5)  # 10 tokens per call
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "first probe", "goal": "IDOR"},
        {"action": "assign", "task": "second probe", "goal": "IDOR"},
        {"action": "finalize", "summary": "done after compaction"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "http://127.0.0.1:8000/a"},
            "rationale": "probe a",
        },
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "http://127.0.0.1:8000/b"},
            "rationale": "probe b",
        },
    )
    router.set_default("VERIFIER", {"confirmed": False, "confidence": 0.1})
    router.push(
        "COMPACTOR",
        {
            "working_memory_summary": "compressed-summary: goals kept, raw HTML dropped",
            "pinned_facts": ["goal: IDOR"],
            "dropped": "verbose HTML bodies",
        },
    )
    gateway = FakeGateway()
    orchestrator = _build_orchestrator(router, gateway, compact_threshold=0.70)

    summary = await orchestrator.run_engagement(engagement_id)

    assert summary.status == "COMPLETED", summary.final_summary
    compactor_requests = router.requests_for("COMPACTOR")
    assert len(compactor_requests) == 1
    compactor_prompt = compactor_requests[0].messages[0].content
    assert "of the model window" in compactor_prompt
    roles = [request.role for request in router.requests]
    assert roles.count("COMPACTOR") == 1

    nodes = await _all(CheckpointNode)
    compaction_nodes = [node for node in nodes if node.node_type is CheckpointNodeType.COMPACTION]
    assert len(compaction_nodes) >= 1
    assert "compressed-summary" in (
        CheckpointStateSnapshot.model_validate(
            compaction_nodes[0].state_snapshot
        ).working_memory_summary
    )


async def test_cancellation_broadcasts_and_marks_cancelled(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, engagement_id = await _create_engagement(client, safety_policy={"max_steps": 10})
    router = ScriptedRouter(usage_tokens=5)
    router.set_default("STRATEGIST", {"action": "assign", "task": "slow probe", "goal": "IDOR"})
    router.set_default(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "http://127.0.0.1:8000/slow"},
            "rationale": "slow",
        },
    )
    gateway = FakeGateway()
    entered = asyncio.Event()

    async def blocking_replay(**call: Any) -> ReplayOutcome:
        entered.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")  # pragma: no cover

    gateway.replay_responder = blocking_replay
    orchestrator = _build_orchestrator(router, gateway)

    task = asyncio.create_task(orchestrator.run_engagement(engagement_id))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    summary = await asyncio.wait_for(task, timeout=5)

    assert summary.status == "CANCELLED"
    assert summary.terminal_reason == "USER_CANCELLED"
    assert gateway.cancel_engagement_calls == [(str(engagement_id), "USER_CANCELLED")]
    engagement = await db_session.get(Engagement, engagement_id)
    assert engagement is not None
    await db_session.refresh(engagement)
    assert engagement.status is EngagementStatus.CANCELLED
    assert engagement.terminal_reason == "USER_CANCELLED"
    nodes = await _all(CheckpointNode)
    assert any((node.payload or {}).get("cancelled") is True for node in nodes)


async def test_hidden_write_tool_is_rejected_in_read_only_engagement(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, engagement_id = await _create_engagement(
        client, mode="READ_ONLY", safety_policy={"max_steps": 3}
    )
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "try write", "goal": "IDOR"},
        {"action": "finalize", "summary": "cannot proceed"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "execute_tool",
            "arguments": {"tool_name": "curl", "arguments_json": '["-sS", "http://127.0.0.1:8000/"]'},
            "rationale": "write attempt",
        },
    )
    gateway = FakeGateway()
    orchestrator = _build_orchestrator(router, gateway)
    summary = await orchestrator.run_engagement(engagement_id)
    assert summary.status == "COMPLETED"
    # The hidden tool was rejected before reaching the runner gateway.
    assert gateway.replay_calls == [] and gateway.tool_calls == []
    nodes = await _all(CheckpointNode)
    tool_nodes = [node for node in nodes if node.node_type is CheckpointNodeType.TOOL_CALL]
    assert tool_nodes
    assert "unavailable in READ_ONLY mode" in str((tool_nodes[0].payload or {})["result"]["error"])
    assert await _all(Finding) == []
