"""Milestone 4 event bus, SSE stream, orchestrator events and embedded gRPC tests."""

from __future__ import annotations

import asyncio
import json
import re
import socket
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import grpc
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.pki import get_pki
from app.domain.enums import CheckpointNodeType, EngagementStatus, OperationMode
from app.domain.models.engagement import CheckpointNode, Engagement
from app.events import (
    EVENT_CHECKPOINT_CREATED,
    EVENT_ENGAGEMENT_STATUS,
    EVENT_FINDING_DISCOVERED,
    EVENT_GATEWAY_ALERT,
    EVENT_TOOL_OUTPUT_CHUNK,
    EVENT_TRAFFIC_TELEMETRY,
    InMemoryEventBus,
)
from app.gen.runner.v1 import runner_pb2, runner_pb2_grpc
from app.infra.runner_hub import RunnerSessionHub
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.grpc_helpers import enroll_runner, ssl_credentials
from tests.helpers import (
    bearer,
    create_user_and_join,
    create_workspace,
    register,
)

_FRAME_RE = re.compile(r"id: (\d+)\nevent: ([^\n]+)\ndata: (\{.*?\})\n\n", re.DOTALL)


def _parse_sse(body: str) -> list[tuple[str, str, dict[str, Any]]]:
    frames: list[tuple[str, str, dict[str, Any]]] = []
    for match in _FRAME_RE.finditer(body):
        event_id, event_type, raw_data = match.groups()
        frames.append((event_id, event_type, json.loads(raw_data)))
    return frames


@pytest_asyncio.fixture()
async def event_engine(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=5)
    gateway = FakeGateway()
    hub = RunnerSessionHub()
    engine = make_test_engine(router, gateway, hub=hub)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(
            client=client, engine=engine, router=router, gateway=gateway, hub=hub, app=application
        )


async def _setup_engagement(
    client: AsyncClient, *, mode: str = "ACTIVE_VERIFY"
) -> tuple[str, str, str]:
    token, _ = await register(client, "events-owner@example.com")
    workspace = await create_workspace(client, token, "Events WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "Events Engagement", "operation_mode": mode},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], response.json()["data"]["id"]


async def test_in_memory_bus_publish_subscribe_resume_and_buffer() -> None:
    bus = InMemoryEventBus(max_events=5)
    await bus.start()
    e1, e2 = str(uuid.uuid4()), str(uuid.uuid4())
    ids = [await bus.publish(e1, EVENT_TRAFFIC_TELEMETRY, {"i": i}) for i in range(3)]
    await bus.publish(e2, EVENT_TRAFFIC_TELEMETRY, {"other": True})
    assert ids == ["1", "2", "3"]
    assert await bus.publish(None, EVENT_TRAFFIC_TELEMETRY, {}) == ""
    assert await bus.publish("", EVENT_TRAFFIC_TELEMETRY, {}) == ""

    collected: list[str] = []
    async for event in bus.subscribe(e1):
        collected.append(event.id)
        if len(collected) == 3:
            break
    assert collected == ["1", "2", "3"]

    resumed: list[tuple[str, int]] = []
    async for event in bus.subscribe(e1, last_event_id="1"):
        resumed.append((event.id, int(event.data["i"])))
        if len(resumed) == 2:
            break
    assert resumed == [("2", 1), ("3", 2)]

    # Invalid ids are treated as a fresh subscription.
    first = await anext(bus.subscribe(e1, last_event_id="not-a-number"))
    assert first.id == "1"

    # Buffer bounds: max_events=5 keeps only the latest 5 ids.
    for i in range(6):
        await bus.publish(e1, EVENT_TRAFFIC_TELEMETRY, {"tail": i})
    buffered = bus.buffered(e1)
    assert len(buffered) == 5
    assert [event.id for event in buffered] == ["6", "7", "8", "9", "10"]
    assert [int(event.data["tail"]) for event in buffered] == [1, 2, 3, 4, 5]
    assert bus.last_sequence == 10
    await bus.close()


async def test_in_memory_bus_live_delivery() -> None:
    bus = InMemoryEventBus()
    eid = str(uuid.uuid4())
    stream = bus.subscribe(eid)
    received: list[str] = []

    async def consume() -> None:
        async for event in stream:
            received.append(event.type)
            if len(received) == 2:
                break

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)
    await bus.publish(eid, EVENT_CHECKPOINT_CREATED, {"n": 1})
    await bus.publish(eid, EVENT_ENGAGEMENT_STATUS, {"status": "RUNNING"})
    await asyncio.wait_for(task, timeout=2.0)
    assert received == [EVENT_CHECKPOINT_CREATED, EVENT_ENGAGEMENT_STATUS]


async def test_sse_endpoint_streams_and_resumes_with_last_event_id(
    event_engine: SimpleNamespace,
) -> None:
    client: AsyncClient = event_engine.client
    bus: InMemoryEventBus = event_engine.engine.events
    token, _ws, eid = await _setup_engagement(client)
    await bus.publish(eid, EVENT_CHECKPOINT_CREATED, {"id": "cp-1", "node_type": "PLAN"})
    await bus.publish(
        eid,
        EVENT_TRAFFIC_TELEMETRY,
        {"method": "GET", "url": "http://target.test/a", "status_code": 200},
    )
    await bus.publish(eid, EVENT_TOOL_OUTPUT_CHUNK, {"task_id": "t1", "text": "hello"})
    await bus.publish(eid, EVENT_FINDING_DISCOVERED, {"finding_id": "f-1", "title": "IDOR"})

    url = f"/api/v1/engagements/{eid}/events?max_events=2"
    response = await client.get(url, headers=bearer(token))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "no-cache" in response.headers["cache-control"]
    assert response.text.startswith("retry: 3000\n\n")
    frames = _parse_sse(response.text)
    assert [frame[1] for frame in frames] == [EVENT_CHECKPOINT_CREATED, EVENT_TRAFFIC_TELEMETRY]
    first_id = frames[0][0]
    assert frames[0][2]["id"] == first_id == "1"
    assert frames[0][2]["engagement_id"] == eid
    assert frames[0][2]["data"] == {"id": "cp-1", "node_type": "PLAN"}
    assert frames[0][2]["timestamp"]

    resumed = await client.get(
        url,
        headers={**bearer(token), "Last-Event-ID": first_id},
    )
    assert resumed.status_code == 200
    resumed_frames = _parse_sse(resumed.text)
    assert [frame[1] for frame in resumed_frames] == [
        EVENT_TRAFFIC_TELEMETRY,
        EVENT_TOOL_OUTPUT_CHUNK,
    ]
    assert [frame[0] for frame in resumed_frames] == ["2", "3"]

    # Query-string fallback for clients that cannot set the header.
    resumed_query = await client.get(
        f"/api/v1/engagements/{eid}/events?last_event_id=3&max_events=1",
        headers=bearer(token),
    )
    query_frames = _parse_sse(resumed_query.text)
    assert [(f[0], f[1]) for f in query_frames] == [("4", EVENT_FINDING_DISCOVERED)]


async def test_sse_endpoint_auth_and_membership(event_engine: SimpleNamespace) -> None:
    client: AsyncClient = event_engine.client
    token, ws_id, eid = await _setup_engagement(client)
    url = f"/api/v1/engagements/{eid}/events?max_events=1"

    anonymous = await client.get(url)
    assert anonymous.status_code == 401
    assert anonymous.headers["content-type"].startswith("application/problem+json")

    outsider_token, _ = await register(client, "events-outsider@example.com")
    outsider = await client.get(url, headers=bearer(outsider_token))
    assert outsider.status_code == 404

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "events-auditor@example.com", "SECURITY_AUDITOR"
    )
    await event_engine.engine.events.publish(eid, EVENT_ENGAGEMENT_STATUS, {"status": "DRAFT"})
    auditor = await client.get(url, headers=bearer(auditor_token))
    assert auditor.status_code == 200
    assert _parse_sse(auditor.text)[0][1] == EVENT_ENGAGEMENT_STATUS

    missing = await client.get(
        f"/api/v1/engagements/{uuid.uuid4()}/events?max_events=1", headers=bearer(token)
    )
    assert missing.status_code == 404


async def test_orchestrator_finalize_emits_checkpoint_and_status_events(
    event_engine: SimpleNamespace,
) -> None:
    client: AsyncClient = event_engine.client
    router: ScriptedRouter = event_engine.router
    bus: InMemoryEventBus = event_engine.engine.events
    token, _ws, eid = await _setup_engagement(client)
    router.push(
        "STRATEGIST",
        {"action": "finalize", "summary": "No exploitable issues remain"},
    )
    control = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "start"},
        headers=bearer(token),
    )
    assert control.status_code == 200, control.text

    async def status_completed() -> bool:
        return any(
            event.type == EVENT_ENGAGEMENT_STATUS and event.data.get("status") == "COMPLETED"
            for event in bus.buffered(eid)
        )

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not await status_completed():
        await asyncio.sleep(0.05)
    events = bus.buffered(eid)
    types = [event.type for event in events]
    assert EVENT_ENGAGEMENT_STATUS in types
    assert EVENT_CHECKPOINT_CREATED in types
    statuses = [e.data["status"] for e in events if e.type == EVENT_ENGAGEMENT_STATUS]
    assert statuses[0] == "RUNNING"
    assert "COMPLETED" in statuses
    checkpoints = [e.data for e in events if e.type == EVENT_CHECKPOINT_CREATED]
    assert checkpoints[0]["node_type"] == "PLAN"
    assert checkpoints[0]["payload"].get("root") is True
    final_nodes = [cp for cp in checkpoints if cp["payload"].get("finalized")]
    assert len(final_nodes) == 1
    assert final_nodes[0]["payload"]["summary"] == "No exploitable issues remain"


async def test_control_and_fork_publish_events(
    event_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = event_engine.client
    bus: InMemoryEventBus = event_engine.engine.events
    token, _ws, eid = await _setup_engagement(client)
    paused = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "pause"},
        headers=bearer(token),
    )
    assert paused.status_code == 200
    status_events = [
        event for event in bus.buffered(eid) if event.type == EVENT_ENGAGEMENT_STATUS
    ]
    assert status_events[-1].data["status"] == "PAUSED"
    assert status_events[-1].data["terminal_reason"] == "USER_PAUSED"

    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    root = CheckpointNode(
        engagement_id=engagement.id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={"active_goals": ["g"], "working_memory_summary": "root"},
        payload={"root": True},
    )
    db_session.add(root)
    await db_session.commit()

    forked = await client.post(
        f"/api/v1/engagements/{eid}/checkpoints/{root.id}/fork",
        json={"branch_name": "branch-x", "instruction_override": "try harder"},
        headers=bearer(token),
    )
    assert forked.status_code == 201, forked.text
    fork_id = forked.json()["data"]["checkpoint"]["id"]
    created = [
        event.data
        for event in bus.buffered(eid)
        if event.type == EVENT_CHECKPOINT_CREATED and event.data["id"] == fork_id
    ]
    assert len(created) == 1
    assert created[0]["branch_name"] == "branch-x"
    assert created[0]["node_type"] == "HUMAN_INTERVENTION"
    assert created[0]["parent_id"] == str(root.id)


async def test_grpc_runner_events_are_published_to_bus(grpc_env: SimpleNamespace) -> None:
    env = grpc_env
    eid = str(uuid.uuid4())
    runner_id, cert_pem, key_pem, _response = await enroll_runner(
        env.endpoints.enrollment_address,
        env.pki.ca_cert_pem,
        env.token,
        runner_name="event-runner",
    )
    env.hub.bind_task("task-42", eid)
    creds = ssl_credentials(env.pki.ca_cert_pem, cert_pem=cert_pem, key_pem=key_pem)
    now_ms = int(time.time() * 1000)

    async def event_stream() -> AsyncIterator[runner_pb2.RunnerEvent]:
        yield runner_pb2.RunnerEvent(
            traffic_batch=runner_pb2.TrafficTelemetryBatch(
                items=[
                    runner_pb2.TrafficSummary(
                        engagement_id=eid,
                        checkpoint_node_id="cp-9",
                        method="POST",
                        url="http://target.test/login",
                        status_code=403,
                        latency_ms=42,
                        response_bytes=512,
                        block_reason="READ_ONLY_BLOCKED",
                        evidence_sha256="b" * 64,
                    )
                ]
            )
        )
        yield runner_pb2.RunnerEvent(
            gateway_alert=runner_pb2.GatewayAlertEvent(
                alert_type=runner_pb2.GATEWAY_ALERT_TYPE_WAF_DETECTED,
                engagement_id=eid,
                host="target.test",
                detail="cloudflare",
                metric_value=2.0,
                checkpoint_node_id="cp-9",
                timestamp_ms=now_ms,
            )
        )
        yield runner_pb2.RunnerEvent(
            tool_output=runner_pb2.ToolOutputChunk(
                task_id="task-42", stream="stdout", text="hello runner\n", seq=1
            )
        )
        await asyncio.sleep(0.3)

    async with grpc.aio.secure_channel(env.endpoints.mtls_address, creds) as channel:
        stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
        call = stub.EstablishSession(event_stream())
        await asyncio.wait_for(
            env.hub.wait_until(lambda: len(env.events.buffered(eid)) >= 3, timeout=5), timeout=6
        )
        async for _ in call:
            pass

    events = env.events.buffered(eid)
    by_type = {event.type: event for event in events}
    assert set(by_type) == {
        EVENT_TRAFFIC_TELEMETRY,
        EVENT_GATEWAY_ALERT,
        EVENT_TOOL_OUTPUT_CHUNK,
    }
    telemetry = by_type[EVENT_TRAFFIC_TELEMETRY].data
    assert telemetry["method"] == "POST"
    assert telemetry["status_code"] == 403
    assert telemetry["block_reason"] == "READ_ONLY_BLOCKED"
    assert telemetry["checkpoint_node_id"] == "cp-9"
    alert = by_type[EVENT_GATEWAY_ALERT].data
    assert alert["alert_type"] == "GATEWAY_ALERT_TYPE_WAF_DETECTED"
    assert alert["host"] == "target.test"
    assert alert["runner_id"] == runner_id
    chunk = by_type[EVENT_TOOL_OUTPUT_CHUNK].data
    assert chunk == {"task_id": "task-42", "stream": "stdout", "text": "hello runner\n", "seq": 1}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_embedded_grpc_lifespan_shares_hub_and_publishes_events(
    _clean_database: None, tmp_path: Path
) -> None:
    enroll_port = _free_port()
    mtls_port = _free_port()
    while mtls_port == enroll_port:
        mtls_port = _free_port()
    settings = Settings(
        event_bus="memory",
        grpc_embed_enabled=True,
        grpc_host="127.0.0.1",
        grpc_port=enroll_port,
        grpc_mtls_port=mtls_port,
        pki_dir=str(tmp_path / "pki"),
        evidence_backend="local",
        evidence_local_dir=str(tmp_path / "evidence"),
    )
    engine = make_test_engine(ScriptedRouter(), FakeGateway(), hub=RunnerSessionHub())
    application = create_app(settings, engine=engine)
    transport = ASGITransport(app=application)
    async with application.router.lifespan_context(application):
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            owner_token, _ = await register(client, "embed-owner@example.com")
            workspace = await create_workspace(client, owner_token, "Embedded WS")
            token_response = await client.post(
                f"/api/v1/workspaces/{workspace['id']}/runner-tokens",
                json={"ttl_minutes": 10, "preset_labels": {"pool": "embedded"}},
                headers=bearer(owner_token),
            )
            assert token_response.status_code == 201, token_response.text
            bootstrap = token_response.json()["data"]["token"]
            endpoints = application.state.grpc_endpoints
            assert endpoints is not None
            assert application.state.engine.events is not None
            pki_bus = endpoints.servicer._events  # noqa: SLF001 - event bus wiring check
            assert pki_bus is application.state.engine.events

            runner_id, cert_pem, key_pem, _ = await enroll_runner(
                endpoints.enrollment_address,
                get_pki(settings.pki_dir, settings.runner_cert_ttl_days).ca_cert_pem,
                bootstrap,
                runner_name="embedded-runner",
                labels={"pool": "embedded"},
            )
            creds = ssl_credentials(
                get_pki(settings.pki_dir, settings.runner_cert_ttl_days).ca_cert_pem,
                cert_pem=cert_pem,
                key_pem=key_pem,
            )
            eid = str(uuid.uuid4())
            assert engine.hub is not None

            async def stream() -> AsyncIterator[runner_pb2.RunnerEvent]:
                yield runner_pb2.RunnerEvent(
                    traffic_batch=runner_pb2.TrafficTelemetryBatch(
                        items=[
                            runner_pb2.TrafficSummary(
                                engagement_id=eid,
                                method="GET",
                                url="http://target.test/embedded",
                                status_code=200,
                                latency_ms=5,
                                response_bytes=10,
                            )
                        ]
                    )
                )
                await asyncio.sleep(0.4)

            async with grpc.aio.secure_channel(endpoints.mtls_address, creds) as channel:
                stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
                call = stub.EstablishSession(stream())
                assert await engine.hub.wait_online(runner_id, timeout=5)
                listed = await client.get(
                    f"/api/v1/workspaces/{workspace['id']}/runners",
                    headers=bearer(owner_token),
                )
                assert listed.status_code == 200, listed.text
                runners = listed.json()["data"]
                assert len(runners) == 1
                assert runners[0]["id"] == runner_id
                assert runners[0]["online"] is True
                assert runners[0]["labels"] == {"pool": "embedded"}
                await asyncio.wait_for(
                    engine.hub.wait_until(
                        lambda: bool(engine.events.buffered(eid)), timeout=5
                    ),
                    timeout=6,
                )
                async for _ in call:
                    pass
            buffered = engine.events.buffered(eid)
            assert any(event.type == EVENT_TRAFFIC_TELEMETRY for event in buffered)
    assert application.state.grpc_endpoints is None


async def test_engagement_patch_and_side_questions(
    event_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = event_engine.client
    token, ws_id, eid = await _setup_engagement(client, mode="READ_ONLY")
    patched = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={"operation_mode": "ACTIVE_VERIFY", "name": "Renamed"},
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["operation_mode"] == "ACTIVE_VERIFY"
    assert data["name"] == "Renamed"

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "patch-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={"operation_mode": "READ_ONLY"},
        headers=bearer(auditor_token),
    )
    assert denied.status_code == 403

    questions = await client.get(
        f"/api/v1/engagements/{eid}/side-questions", headers=bearer(token)
    )
    assert questions.status_code == 200
    assert questions.json()["data"] == []
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    assert engagement.status is EngagementStatus.DRAFT
    assert engagement.operation_mode is OperationMode.ACTIVE_VERIFY
