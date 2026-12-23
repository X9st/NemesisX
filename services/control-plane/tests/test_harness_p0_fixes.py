"""Regression tests for P0 harness fixes."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.domain.enums import EngagementStatus, RunnerStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.infra import RunnerNode
from app.domain.models.memory import ExperienceMemory
from app.engine.fork_service import create_fork_checkpoint
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import HubRunnerGateway
from app.engine.runtime import build_engine_runtime
from app.engine.tools import build_default_tool_registry
from app.gen.runner.v1 import runner_pb2
from app.infra.db import get_sessionmaker
from app.infra.runner_hub import RunnerSessionHub
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


async def _setup_engagement(
    client: AsyncClient,
    email: str,
    *,
    mode: str = "ACTIVE_VERIFY",
    runner_selector: dict[str, str] | None = None,
) -> tuple[str, str, uuid.UUID]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "P0 Harness WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "P0 Harness Engagement",
            "description": "Recon https://target.example/",
            "operation_mode": mode,
            "runner_selector": runner_selector or {},
            "skill_ids": [],
            "mcp_server_ids": [],
            "custom_tool_ids": [],
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], uuid.UUID(response.json()["data"]["id"])


class BlockingRouter(ScriptedRouter):
    """Hold the first STRATEGIST call so tests can observe an active run."""

    def __init__(self) -> None:
        super().__init__(usage_tokens=5)
        self.first_started = asyncio.Event()
        self.release = asyncio.Event()
        self._strategist_calls = 0

    async def complete(self, request: Any) -> Any:
        metadata = request.metadata if isinstance(request.metadata, dict) else {}
        if metadata.get("prompt_role") == "planning_intake":
            return await super().complete(request)
        if request.role == "STRATEGIST":
            self._strategist_calls += 1
            if self._strategist_calls == 1:
                self.first_started.set()
                await self.release.wait()
        return await super().complete(request)


async def _tool_payloads(engagement_id: uuid.UUID) -> dict[str, dict[str, Any]]:
    async with get_sessionmaker()() as session:
        nodes = (
            (
                await session.execute(
                    select(CheckpointNode)
                    .where(
                        CheckpointNode.engagement_id == engagement_id,
                        CheckpointNode.node_type == "TOOL_CALL",
                    )
                    .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
                )
            )
            .scalars()
            .all()
        )
    return {
        str((node.payload or {}).get("tool")): node.payload
        for node in nodes
    }


async def test_read_only_executes_replay_http_search_assets_and_memory_search(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id, engagement_id = await _setup_engagement(
        client, "p0-readonly@example.com", mode="READ_ONLY"
    )
    asset = await client.post(
        f"/api/v1/workspaces/{ws_id}/assets",
        json={
            "asset_type": "WEB_APP",
            "identifier": "https://target.example/",
            "normalized_host": "target.example",
            "tags": ["p0"],
        },
        headers=bearer(token),
    )
    assert asset.status_code == 201, asset.text
    embedder = HashEmbedder()
    db_session.add(
        ExperienceMemory(
            workspace_id=uuid.UUID(ws_id),
            tech_fingerprints=[],
            vuln_class="IDOR",
            obstacle_summary="Historical IDOR on order detail",
            bypass_strategy_md="Replay GET /orders with another token",
            embedding=embedder.embed("idor order detail"),
            confidence_score=0.9,
            usage_count=0,
        )
    )
    await db_session.commit()

    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Search workspace assets", "goal": "map surface"},
        {"action": "assign", "task": "Search past experiences", "goal": "reuse lessons"},
        {"action": "assign", "task": "Fetch homepage", "goal": "baseline"},
        {"action": "finalize", "summary": "read-only recon done"},
    )
    router.push(
        "OPERATOR",
        {"tool": "search_assets", "arguments": {"query": "type = 'WEB_APP'"}},
        {"tool": "memory_search", "arguments": {"query": "idor order detail"}},
        {
            "tool": "replay_http",
            "arguments": {"method": "GET", "url": "https://target.example/"},
        },
    )
    router.push("VERIFIER", {"confirmed": False, "confidence": 0.1})
    gateway = FakeGateway()
    orchestrator = Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=embedder,
        config=OrchestratorConfig(),
    )
    summary = await orchestrator.run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    assert len(gateway.replay_calls) == 1

    payloads = await _tool_payloads(engagement_id)
    assert set(payloads) == {"search_assets", "memory_search", "replay_http"}
    assets_body = str((payloads["search_assets"]["result"] or {}).get("body_excerpt") or "")
    assert "https://target.example/" in assets_body
    memory_body = str((payloads["memory_search"]["result"] or {}).get("body_excerpt") or "")
    assert "Historical IDOR on order detail" in memory_body
    replay_result = payloads["replay_http"]["result"] or {}
    assert "unavailable in READ_ONLY mode" not in str(replay_result.get("error") or "")
    assert replay_result.get("status_code") == 200


async def test_duplicate_start_is_rejected_while_active_run_exists(
    client: AsyncClient,
) -> None:
    token, _ws, engagement_id = await _setup_engagement(client, "p0-dup-start@example.com")
    router = BlockingRouter()
    router.push("STRATEGIST", {"action": "finalize", "summary": "finished"})
    engine = build_engine_runtime(
        settings=Settings(), router=router, gateway=FakeGateway()
    )
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as api_client:
        started = await api_client.post(
            f"/api/v1/engagements/{engagement_id}/control",
            json={"action": "start"},
            headers=bearer(token),
        )
        assert started.status_code == 200, started.text
        await asyncio.wait_for(router.first_started.wait(), timeout=5)
        duplicate = await api_client.post(
            f"/api/v1/engagements/{engagement_id}/control",
            json={"action": "start"},
            headers=bearer(token),
        )
        assert duplicate.status_code == 409, duplicate.text
        duplicate_resume = await api_client.post(
            f"/api/v1/engagements/{engagement_id}/control",
            json={"action": "resume"},
            headers=bearer(token),
        )
        assert duplicate_resume.status_code == 409, duplicate_resume.text
        assert engine.has_active_run(engagement_id)
        router.release.set()
        await engine.aclose()


async def test_pause_stays_paused_and_is_not_overwritten_as_cancelled(
    client: AsyncClient,
) -> None:
    token, _ws, engagement_id = await _setup_engagement(client, "p0-pause@example.com")
    router = BlockingRouter()
    router.push("STRATEGIST", {"action": "finalize", "summary": "never reached"})
    engine = build_engine_runtime(
        settings=Settings(), router=router, gateway=FakeGateway()
    )
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as api_client:
        started = await api_client.post(
            f"/api/v1/engagements/{engagement_id}/control",
            json={"action": "start"},
            headers=bearer(token),
        )
        assert started.status_code == 200, started.text
        await asyncio.wait_for(router.first_started.wait(), timeout=5)
        paused = await api_client.post(
            f"/api/v1/engagements/{engagement_id}/control",
            json={"action": "pause"},
            headers=bearer(token),
        )
        assert paused.status_code == 200, paused.text
        assert paused.json()["data"]["status"] == "PAUSED"
        await asyncio.sleep(0.1)
        fetched = await api_client.get(
            f"/api/v1/engagements/{engagement_id}", headers=bearer(token)
        )
        data = fetched.json()["data"]
        assert data["status"] == "PAUSED"
        assert data["terminal_reason"] == "USER_PAUSED"
        assert not engine.has_active_run(engagement_id)
        async with get_sessionmaker()() as session:
            nodes = (
                (
                    await session.execute(
                        select(CheckpointNode).where(
                            CheckpointNode.engagement_id == engagement_id
                        )
                    )
                )
                .scalars()
                .all()
            )
        assert not any((node.payload or {}).get("cancelled") is True for node in nodes)
        await engine.aclose()


async def test_aclose_marks_running_engagement_paused_for_resume(
    client: AsyncClient,
) -> None:
    _token, _ws, engagement_id = await _setup_engagement(client, "p0-aclose@example.com")
    router = BlockingRouter()
    router.push("STRATEGIST", {"action": "finalize", "summary": "never reached"})
    engine = build_engine_runtime(
        settings=Settings(), router=router, gateway=FakeGateway()
    )
    task = engine.start_engagement(engagement_id)
    await asyncio.wait_for(router.first_started.wait(), timeout=5)
    await engine.aclose()
    summary = await asyncio.wait_for(task, timeout=5)
    assert summary.status == "PAUSED"
    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        assert engagement.status is EngagementStatus.PAUSED
        assert engagement.terminal_reason == "SERVER_SHUTDOWN"


async def test_fork_branch_does_not_complete_engagement_while_main_run_is_active(
    client: AsyncClient, db_session: Any
) -> None:
    _token, _ws, engagement_id = await _setup_engagement(client, "p0-fork@example.com")
    router = BlockingRouter()
    router.push(
        "STRATEGIST",
        {"action": "finalize", "summary": "side branch done", "blocked_reason": "需要登录凭证"},
        {"action": "finalize", "summary": "main done"},
    )
    engine = build_engine_runtime(
        settings=Settings(), router=router, gateway=FakeGateway()
    )
    main_task = engine.start_engagement(engagement_id)
    await asyncio.wait_for(router.first_started.wait(), timeout=5)

    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        latest = await session.scalar(
            select(CheckpointNode)
            .where(CheckpointNode.engagement_id == engagement_id)
            .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
            .limit(1)
        )
        assert latest is not None
        fork_node = await create_fork_checkpoint(
            session,
            engagement=engagement,
            checkpoint_id=latest.id,
            branch_name="branch-side",
            instruction_override="quick side check",
        )
        await session.commit()
    side_task = engine.start_branch(
        engagement_id,
        start_checkpoint_id=fork_node.id,
        branch_name="branch-side",
        instruction_override="quick side check",
    )
    await asyncio.wait_for(side_task, timeout=5)
    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        await session.refresh(engagement)
        assert engagement.status is EngagementStatus.RUNNING
    router.release.set()
    await asyncio.wait_for(main_task, timeout=5)
    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        await session.refresh(engagement)
        assert engagement.status is EngagementStatus.COMPLETED


async def test_runner_selector_routes_commands_to_matching_runner(
    client: AsyncClient, db_session: Any
) -> None:
    _token, _ws, engagement_id = await _setup_engagement(
        client, "p0-selector@example.com", runner_selector={"zone": "intranet"}
    )
    runner_dmz = uuid.uuid4()
    runner_intranet = uuid.uuid4()
    db_session.add_all(
        [
            RunnerNode(
                id=runner_dmz,
                workspace_id=None,
                name="runner-dmz",
                labels={"zone": "dmz"},
                status=RunnerStatus.ONLINE,
            ),
            RunnerNode(
                id=runner_intranet,
                workspace_id=None,
                name="runner-intranet",
                labels={"zone": "intranet"},
                status=RunnerStatus.ONLINE,
            ),
        ]
    )
    await db_session.commit()
    hub = RunnerSessionHub()
    conn_dmz = await hub.register(str(runner_dmz))
    conn_intranet = await hub.register(str(runner_intranet))
    gateway = HubRunnerGateway(hub, session_factory=get_sessionmaker())
    task = asyncio.create_task(
        gateway.replay_http(
            engagement_id=str(engagement_id),
            checkpoint_node_id="cp-1",
            method="GET",
            url="https://target.example/",
        )
    )
    replay_cmd: Any = None
    for _ in range(100):
        while not conn_intranet.queue.empty():
            command = conn_intranet.queue.get_nowait()
            if command.WhichOneof("payload") == "replay_http":
                replay_cmd = command
        if replay_cmd is not None:
            break
        await asyncio.sleep(0.02)
    assert replay_cmd is not None
    assert conn_dmz.queue.empty()
    await hub.record_replay_result(
        str(runner_intranet),
        runner_pb2.ReplayResultEvent(
            replay_id=replay_cmd.replay_http.replay_id,
            task_id=replay_cmd.replay_http.task_id,
            engagement_id=str(engagement_id),
            status_code=200,
            headers={},
            body=b"ok",
            duration_ms=5,
        ),
    )
    outcome = await asyncio.wait_for(task, timeout=5)
    assert outcome.status_code == 200
    assert outcome.body == "ok"
