"""NATS JetStream event bus integration tests (skipped when NATS is unreachable)."""

from __future__ import annotations

import asyncio
import socket
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.events import NatsEventBus, connect_event_bus
from app.events.bus import InMemoryEventBus
from app.events.types import EVENT_ENGAGEMENT_STATUS, EVENT_TRAFFIC_TELEMETRY
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_workspace, register

NATS_URL = "nats://127.0.0.1:4222"


def _nats_reachable() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 4222), timeout=0.5):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _nats_reachable(), reason="NATS server is not reachable on 127.0.0.1:4222"
)


async def test_nats_bus_publish_subscribe_and_resume() -> None:
    bus = NatsEventBus(NATS_URL)
    await bus.start()
    try:
        eid = str(uuid.uuid4())
        ids: list[str] = []
        for index in range(3):
            ids.append(
                await bus.publish(
                    eid, EVENT_TRAFFIC_TELEMETRY, {"index": index}, workspace_id=None
                )
            )
        assert all(event_id.isdigit() for event_id in ids)
        assert [int(i) for i in ids] == sorted(int(i) for i in ids)
        assert len(set(ids)) == 3

        collected: list[tuple[str, dict[str, object]]] = []
        async for event in bus.subscribe(eid):
            collected.append((event.id, event.data))
            if len(collected) == 3:
                break
        assert [item[0] for item in collected] == ids
        assert [item[1]["index"] for item in collected] == [0, 1, 2]

        resumed: list[tuple[str, int]] = []
        async for event in bus.subscribe(eid, last_event_id=ids[0]):
            resumed.append((event.id, int(str(event.data["index"]))))
            if len(resumed) == 2:
                break
        assert resumed == [(ids[1], 1), (ids[2], 2)]

        # Live event published while a resumed subscription is waiting.
        received: list[tuple[str, str]] = []

        async def consume() -> None:
            async for event in bus.subscribe(eid, last_event_id=ids[-1]):
                received.append((event.id, event.type))
                break

        waiter = __import__("asyncio").create_task(consume())
        await __import__("asyncio").sleep(0.3)
        live_id = await bus.publish(eid, EVENT_ENGAGEMENT_STATUS, {"status": "COMPLETED"})
        await __import__("asyncio").wait_for(waiter, timeout=5)
        assert received == [(live_id, EVENT_ENGAGEMENT_STATUS)]
    finally:
        await bus.close()


async def test_connect_event_bus_uses_nats_and_falls_back_to_memory() -> None:
    bus = await connect_event_bus(Settings(event_bus="nats", nats_url=NATS_URL))
    try:
        assert isinstance(bus, NatsEventBus)
    finally:
        await bus.close()
    fallback = await connect_event_bus(
        Settings(event_bus="nats", nats_url="nats://127.0.0.1:1")
    )
    assert isinstance(fallback, InMemoryEventBus)
    memory = await connect_event_bus(Settings(event_bus="memory"))
    assert isinstance(memory, InMemoryEventBus)


async def test_sse_resumes_from_nats_stream(_clean_database: None) -> None:
    bus = NatsEventBus(NATS_URL)
    await bus.start()
    try:
        engine = make_test_engine(ScriptedRouter(), FakeGateway())
        engine.events = bus
        application = create_app(Settings(event_bus="memory"), engine=engine)
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            token, _ = await register(client, "nats-owner@example.com")
            workspace = await create_workspace(client, token, "NATS WS")
            created = await client.post(
                f"/api/v1/workspaces/{workspace['id']}/engagements",
                json={"name": "NATS Engagement"},
                headers=bearer(token),
            )
            assert created.status_code == 201, created.text
            eid = created.json()["data"]["id"]
            first = await bus.publish(eid, EVENT_ENGAGEMENT_STATUS, {"status": "RUNNING"})
            second = await bus.publish(eid, EVENT_TRAFFIC_TELEMETRY, {"url": "http://t.test/"})
            await bus.publish(eid, EVENT_ENGAGEMENT_STATUS, {"status": "COMPLETED"})

            response = await client.get(
                f"/api/v1/engagements/{eid}/events?max_events=3", headers=bearer(token)
            )
            assert response.status_code == 200, response.text
            assert response.text.count("event: ") == 3
            assert f"id: {first}" in response.text
            assert f"id: {second}" in response.text

            resumed = await client.get(
                f"/api/v1/engagements/{eid}/events?max_events=1",
                headers={**bearer(token), "Last-Event-ID": second},
            )
            assert resumed.status_code == 200
            assert "event: engagement.status" in resumed.text
            assert 'event: traffic.telemetry' not in resumed.text
            assert 'event: checkpoint.created' not in resumed.text
    finally:
        await bus.close()


async def test_nats_bus_subscribe_all_replay_and_live() -> None:
    bus = NatsEventBus(NATS_URL)
    await bus.start()
    try:
        eid = str(uuid.uuid4())
        replay_marker = await bus.publish(
            eid, EVENT_TRAFFIC_TELEMETRY, {"marker": "replay-all"}
        )
        found_replay = False

        async def scan_history() -> None:
            nonlocal found_replay
            async for event in bus.subscribe_all(replay=True):
                if event.id == replay_marker:
                    found_replay = True
                    break

        await asyncio.wait_for(scan_history(), timeout=10)
        assert found_replay

        received: list[tuple[str, str]] = []

        async def consume_live() -> None:
            async for event in bus.subscribe_all():
                received.append((event.id, str(event.data.get("marker"))))
                if event.data.get("marker") == "live-only":
                    break

        consumer = asyncio.create_task(consume_live())
        await asyncio.sleep(0.5)
        live_id = await bus.publish(
            eid, EVENT_ENGAGEMENT_STATUS, {"marker": "live-only"}
        )
        await asyncio.wait_for(consumer, timeout=10)
        assert (live_id, "live-only") in received
        assert all(marker != "replay-all" for _id, marker in received)
    finally:
        await bus.close()
