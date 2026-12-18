"""Milestone 5 closure tests: notification bridge, auto bootstrap, PKI SANs."""

from __future__ import annotations

import asyncio
import socket
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import grpc
import pytest_asyncio
from cryptography import x509
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.pki import ControlPlanePKI
from app.domain.enums import (
    AssetSource,
    AssetType,
    EngagementStatus,
    EvidenceCapsuleType,
    FindingStatus,
    OperationMode,
    Severity,
)
from app.domain.models.asset import Asset
from app.domain.models.engagement import Engagement
from app.domain.models.finding import EvidenceCapsule, Finding
from app.domain.models.identity import Workspace
from app.domain.models.infra import RunnerBootstrapToken, RunnerNode
from app.domain.services.runner_token_service import (
    ensure_auto_bootstrap_token,
    hash_bootstrap_token,
)
from app.events import (
    EVENT_ENGAGEMENT_STATUS,
    EVENT_FINDING_CONFIRMED,
    EVENT_FINDING_DISCOVERED,
    EVENT_GATEWAY_ALERT,
    EVENT_TRAFFIC_TELEMETRY,
    Event,
    InMemoryEventBus,
)
from app.events.types import utc_now_iso
from app.gen.runner.v1 import runner_pb2_grpc
from app.infra.db import get_sessionmaker
from app.infra.runner_hub import RunnerSessionHub
from app.main import create_app
from app.notify import NotificationBridge
from app.notify.bridge import build_notification
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.grpc_helpers import enroll_runner, ssl_credentials
from tests.helpers import bearer, create_workspace, register


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    engine = make_test_engine(ScriptedRouter(), FakeGateway())
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine, app=application)


class RecordingDispatcher:
    """Test double capturing dispatch_workspace_event calls."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = False

    async def dispatch_workspace_event(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        event_type: str,
        severity: Severity | None,
        title: str,
        body: str,
        payload: Any = None,
    ) -> list[Any]:
        del session
        if self.fail:
            raise RuntimeError("dispatcher exploded")
        self.calls.append(
            {
                "workspace_id": workspace_id,
                "event_type": event_type,
                "severity": severity,
                "title": title,
                "body": body,
                "payload": dict(payload or {}),
            }
        )
        return []


async def _wait_for(predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return bool(predicate())


async def _seed_workspace_engagement(
    db_session: AsyncSession, *, name: str = "Notify WS"
) -> tuple[uuid.UUID, uuid.UUID]:
    workspace = Workspace(name=name, slug=f"m5-{uuid.uuid4().hex[:8]}")
    db_session.add(workspace)
    await db_session.flush()
    engagement = Engagement(
        workspace_id=workspace.id,
        name="M5 Engagement",
        status=EngagementStatus.RUNNING,
        operation_mode=OperationMode.ACTIVE_VERIFY,
    )
    db_session.add(engagement)
    await db_session.commit()
    return workspace.id, engagement.id


def _event(
    event_type: str,
    engagement_id: uuid.UUID | str,
    data: dict[str, Any],
    *,
    workspace_id: uuid.UUID | str | None = None,
    event_id: str = "1",
) -> Event:
    return Event(
        id=event_id,
        type=event_type,
        engagement_id=str(engagement_id),
        timestamp=utc_now_iso(),
        data=data,
        workspace_id=str(workspace_id) if workspace_id is not None else None,
    )


async def test_in_memory_subscribe_all_live_replay_and_resume() -> None:
    bus = InMemoryEventBus()
    first = await bus.publish("eng-a", EVENT_TRAFFIC_TELEMETRY, {"n": 0})
    second = await bus.publish("eng-b", EVENT_GATEWAY_ALERT, {"n": 1})

    replayed: list[str] = []
    async for event in bus.subscribe_all(replay=True):
        replayed.append(event.id)
        if len(replayed) == 2:
            break
    assert replayed == [first, second]

    resumed: list[str] = []
    async for event in bus.subscribe_all(last_event_id=first):
        resumed.append(event.id)
        if len(resumed) == 1:
            break
    assert resumed == [second]

    live: list[Event] = []

    async def consume() -> None:
        async for event in bus.subscribe_all():
            live.append(event)
            if len(live) == 1:
                break

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)
    live_id = await bus.publish("eng-c", EVENT_ENGAGEMENT_STATUS, {"status": "RUNNING"})
    await asyncio.wait_for(task, timeout=2.0)
    assert [event.id for event in live] == [live_id]
    assert live[0].data == {"status": "RUNNING"}


async def test_notification_bridge_dispatches_findings_and_gateway_alerts(
    db_session: AsyncSession,
) -> None:
    workspace_id, engagement_id = await _seed_workspace_engagement(db_session)
    dispatcher = RecordingDispatcher()
    bridge = NotificationBridge(
        InMemoryEventBus(), get_sessionmaker(), dispatcher=dispatcher
    )

    discovered = _event(
        EVENT_FINDING_DISCOVERED,
        engagement_id,
        {
            "finding_id": str(uuid.uuid4()),
            "title": "Order detail IDOR",
            "vuln_class": "IDOR",
            "severity": "HIGH",
            "status": "CONFIRMED",
            "engagement_id": str(engagement_id),
        },
        workspace_id=workspace_id,
    )
    results = await bridge.handle_event(discovered)
    assert results == []
    assert len(dispatcher.calls) == 1
    call = dispatcher.calls[0]
    assert call["workspace_id"] == workspace_id
    assert call["event_type"] == EVENT_FINDING_DISCOVERED
    assert call["severity"] is Severity.HIGH
    assert "[新漏洞发现]" in call["title"]
    assert "Order detail IDOR" in call["title"]
    assert "IDOR" in call["body"]
    assert "HIGH" in call["body"]
    assert call["payload"]["event_id"] == "1"

    confirmed = _event(
        EVENT_FINDING_CONFIRMED,
        engagement_id,
        {
            "finding_id": str(uuid.uuid4()),
            "title": "SQL injection in search",
            "vuln_class": "SQLI",
            "severity": "CRITICAL",
            "status": "CONFIRMED",
        },
        workspace_id=None,  # must be resolved from the engagement row
        event_id="2",
    )
    await bridge.handle_event(confirmed)
    confirmed_call = dispatcher.calls[-1]
    assert confirmed_call["workspace_id"] == workspace_id
    assert confirmed_call["event_type"] == EVENT_FINDING_CONFIRMED
    assert confirmed_call["severity"] is Severity.CRITICAL
    assert "[漏洞已确认]" in confirmed_call["title"]
    assert "0-Token 剧本编译" in confirmed_call["body"]

    waf = _event(
        EVENT_GATEWAY_ALERT,
        engagement_id,
        {
            "alert_type": "GATEWAY_ALERT_TYPE_WAF_DETECTED",
            "host": "target.test",
            "detail": "cloudflare",
            "metric_value": 3.0,
            "runner_id": "runner-1",
        },
        workspace_id=None,
        event_id="3",
    )
    await bridge.handle_event(waf)
    waf_call = dispatcher.calls[-1]
    assert waf_call["workspace_id"] == workspace_id
    assert waf_call["event_type"] == EVENT_GATEWAY_ALERT
    assert waf_call["severity"] is Severity.HIGH
    assert waf_call["title"] == "网关 WAF 告警"
    assert "target.test" in waf_call["body"]
    assert "cloudflare" in waf_call["body"]

    degraded = _event(
        EVENT_GATEWAY_ALERT,
        engagement_id,
        {
            "alert_type": "GATEWAY_ALERT_TYPE_TARGET_DEGRADED",
            "host": "api.target.test",
            "detail": "failure rate 0.9",
            "metric_value": 0.9,
        },
        workspace_id=workspace_id,
        event_id="4",
    )
    await bridge.handle_event(degraded)
    degraded_call = dispatcher.calls[-1]
    assert degraded_call["title"] == "网关熔断告警"
    assert "api.target.test" in degraded_call["body"]
    assert bridge.handled_count == 4

    ignored_scope = _event(
        EVENT_GATEWAY_ALERT,
        engagement_id,
        {"alert_type": "GATEWAY_ALERT_TYPE_SCOPE_BLOCKED", "host": "evil.test"},
        event_id="5",
    )
    ignored_read_only = _event(
        EVENT_GATEWAY_ALERT,
        engagement_id,
        {"alert_type": "GATEWAY_ALERT_TYPE_READ_ONLY_BLOCKED", "host": "x"},
        event_id="6",
    )
    traffic = _event(EVENT_TRAFFIC_TELEMETRY, engagement_id, {"url": "x"}, event_id="7")
    unknown_engagement = _event(
        EVENT_FINDING_DISCOVERED,
        uuid.uuid4(),
        {"title": "orphan", "severity": "LOW"},
        event_id="8",
    )
    for event in (ignored_scope, ignored_read_only, traffic, unknown_engagement):
        await bridge.handle_event(event)
    assert len(dispatcher.calls) == 4
    assert bridge.handled_count == 4


def test_build_notification_maps_unknown_severity_safely() -> None:
    event = Event(
        id="9",
        type=EVENT_FINDING_DISCOVERED,
        engagement_id="eng",
        timestamp=utc_now_iso(),
        data={"title": "Odd finding", "severity": "weird"},
    )
    message = build_notification(event)
    assert message is not None
    assert message.severity is Severity.MEDIUM
    assert "Odd finding" in message.title
    assert build_notification(_event(EVENT_TRAFFIC_TELEMETRY, "eng", {})) is None


async def test_notification_bridge_processes_bus_events_and_stops() -> None:
    bus = InMemoryEventBus()
    dispatcher = RecordingDispatcher()
    bridge = NotificationBridge(bus, get_sessionmaker(), dispatcher=dispatcher)
    assert bridge.running is False
    await bridge.stop()  # no-op before start
    await bridge.start()
    assert bridge.running is True
    await bridge.start()  # idempotent
    try:
        eid = str(uuid.uuid4())
        ws = str(uuid.uuid4())
        await bus.publish(
            eid,
            EVENT_FINDING_DISCOVERED,
            {"title": "Live finding", "severity": "HIGH", "vuln_class": "XSS"},
            workspace_id=ws,
        )
        await bus.publish(eid, EVENT_TRAFFIC_TELEMETRY, {"ignored": True}, workspace_id=ws)
        assert await _wait_for(lambda: len(dispatcher.calls) == 1)
        assert dispatcher.calls[0]["title"].endswith("Live finding")
    finally:
        await bridge.stop()
    assert bridge.running is False


async def test_dispatcher_exception_is_swallowed_by_bridge() -> None:
    bus = InMemoryEventBus()
    dispatcher = RecordingDispatcher()
    dispatcher.fail = True
    bridge = NotificationBridge(bus, get_sessionmaker(), dispatcher=dispatcher)
    event = _event(
        EVENT_FINDING_DISCOVERED,
        uuid.uuid4(),
        {"title": "boom", "severity": "HIGH"},
        workspace_id=uuid.uuid4(),
    )
    assert await bridge.handle_event(event) == []
    assert bridge.handled_count == 0


async def test_patch_finding_confirmed_publishes_event_once(
    api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = api.client
    token, _ = await register(client, "m5-owner@example.com")
    workspace = await create_workspace(client, token, "M5 WS")
    created = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "M5 Engagement", "operation_mode": "ACTIVE_VERIFY"},
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    eid = created.json()["data"]["id"]
    ws_uuid = uuid.UUID(workspace["id"])
    eng_uuid = uuid.UUID(eid)
    asset = Asset(
        workspace_id=ws_uuid,
        asset_type=AssetType.WEB_APP,
        identifier="http://m5.target.test",
        normalized_host="m5.target.test",
        source=AssetSource.DISCOVERED,
        tech_stack=[],
        tags=[],
        custom_attrs={},
        risk_score=3.0,
    )
    db_session.add(asset)
    await db_session.flush()
    finding = Finding(
        workspace_id=ws_uuid,
        engagement_id=eng_uuid,
        asset_id=asset.id,
        fingerprint="9" * 64,
        title="Stored XSS in profile",
        vuln_class="XSS",
        severity=Severity.HIGH,
        status=FindingStatus.TRIAGING,
    )
    db_session.add(finding)
    await db_session.flush()
    db_session.add(
        EvidenceCapsule(
            finding_id=finding.id,
            capsule_type=EvidenceCapsuleType.HTTP_TRAFFIC,
            s3_object_key="runner://xss",
            sha256_checksum="a" * 64,
            summary_meta={
                "request": {
                    "method": "GET",
                    "url": "http://m5.target.test/profile",
                    "headers": {"Accept": "text/html"},
                    "body": "",
                },
                "assertions": {"status_code": 200},
            },
        )
    )
    await db_session.commit()

    patched = await client.patch(
        f"/api/v1/findings/{finding.id}/status",
        json={"status": "CONFIRMED"},
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    bus: InMemoryEventBus = api.engine.events
    confirmed_events = [
        event for event in bus.buffered(eid) if event.type == EVENT_FINDING_CONFIRMED
    ]
    assert len(confirmed_events) == 1
    data = confirmed_events[0].data
    assert data["finding_id"] == str(finding.id)
    assert data["title"] == "Stored XSS in profile"
    assert data["vuln_class"] == "XSS"
    assert data["severity"] == "HIGH"
    assert data["confirmed_by_user_id"] is not None
    assert confirmed_events[0].workspace_id == workspace["id"]

    # Same-status PATCH is a no-op and must not publish another confirmation.
    again = await client.patch(
        f"/api/v1/findings/{finding.id}/status",
        json={"status": "CONFIRMED"},
        headers=bearer(token),
    )
    assert again.status_code == 200
    still_one = [
        event for event in bus.buffered(eid) if event.type == EVENT_FINDING_CONFIRMED
    ]
    assert len(still_one) == 1


async def test_ensure_auto_bootstrap_token_is_reusable(_clean_database: None) -> None:
    factory = get_sessionmaker()
    assert await ensure_auto_bootstrap_token(factory, "   ") is False
    plaintext = "compose-auto-bootstrap-secret"
    assert await ensure_auto_bootstrap_token(factory, plaintext) is True
    async with factory() as session:
        row = await session.scalar(
            select(RunnerBootstrapToken).where(
                RunnerBootstrapToken.token_hash == hash_bootstrap_token(plaintext)
            )
        )
        assert row is not None
        assert row.workspace_id is None
        assert row.used_at is None
        assert row.preset_labels == {"auto": "true"}
        assert row.expires_at > datetime.now(UTC) + timedelta(days=3000)
        # Simulate a consumed / expired token; ensure() must re-arm it.
        row.used_at = datetime.now(UTC)
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
    assert await ensure_auto_bootstrap_token(factory, plaintext) is True
    async with factory() as session:
        rows = (
            (
                await session.execute(
                    select(RunnerBootstrapToken).where(
                        RunnerBootstrapToken.token_hash
                        == hash_bootstrap_token(plaintext)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
        assert rows[0].used_at is None
        assert rows[0].expires_at > datetime.now(UTC) + timedelta(days=3000)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_embedded_lifespan_bridge_and_auto_token_compose_flow(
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
        runner_auto_bootstrap_token="embed-auto-bootstrap-token",
        notification_auto_dispatch=True,
    )
    engine = make_test_engine(ScriptedRouter(), FakeGateway(), hub=RunnerSessionHub())
    application = create_app(settings, engine=engine)
    async with application.router.lifespan_context(application):
        bridge = application.state.notification_bridge
        assert bridge is not None
        assert bridge.running is True
        endpoints = application.state.grpc_endpoints
        assert endpoints is not None
        pki = ControlPlanePKI(str(tmp_path / "pki"), 30, ("control-plane",))
        runner_id, cert_pem, key_pem, response = await enroll_runner(
            endpoints.enrollment_address,
            pki.ca_cert_pem,
            "embed-auto-bootstrap-token",
            runner_name="compose-node",
            labels={"pool": "default"},
        )
        assert response.control_plane_endpoint == endpoints.mtls_address
        async with get_sessionmaker()() as session:
            node = await session.get(RunnerNode, uuid.UUID(runner_id))
            assert node is not None
            assert node.labels == {"auto": "true", "pool": "default"}
        creds = ssl_credentials(pki.ca_cert_pem, cert_pem=cert_pem, key_pem=key_pem)
        async with grpc.aio.secure_channel(endpoints.mtls_address, creds) as channel:
            stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
            assert stub is not None
        # Re-running the seed is idempotent while the lifespan is active.
        assert await ensure_auto_bootstrap_token(
            get_sessionmaker(), "embed-auto-bootstrap-token"
        )
    assert application.state.notification_bridge is None
    assert bridge.running is False
    assert application.state.grpc_endpoints is None


def test_settings_parse_comma_separated_env_lists(monkeypatch: Any) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://a:8080,http://b:8080")
    monkeypatch.setenv("GRPC_TLS_EXTRA_SANS", "control-plane,10.0.0.5,node.internal")
    settings = Settings()
    assert settings.cors_origins == ["http://a:8080", "http://b:8080"]
    assert settings.grpc_tls_extra_sans == [
        "control-plane",
        "10.0.0.5",
        "node.internal",
    ]


def test_pki_server_cert_sans_are_configurable_and_regenerated(
    tmp_path: Path,
) -> None:
    pki_dir = str(tmp_path / "pki")
    pki = ControlPlanePKI(pki_dir, 30, ("control-plane", "node.internal", "10.1.2.3"))
    ca_before = Path(pki.ca_cert_path).read_bytes()
    cert_path = Path(pki_dir) / "grpc-server.crt"
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    dns_names = set(san.get_values_for_type(x509.DNSName))
    ips = {str(item) for item in san.get_values_for_type(x509.IPAddress)}
    assert {"localhost", "nemesisx-control-plane", "control-plane", "node.internal"} <= dns_names
    assert {"127.0.0.1", "::1", "10.1.2.3"} <= ips

    # Adding a new SAN regenerates the leaf cert while keeping the same CA.
    rotated = ControlPlanePKI(pki_dir, 30, ("control-plane", "extra.internal"))
    rotated_cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    rotated_san = rotated_cert.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    rotated_dns = set(rotated_san.get_values_for_type(x509.DNSName))
    assert "extra.internal" in rotated_dns
    assert Path(rotated.ca_cert_path).read_bytes() == ca_before
    # A second instance with the same extras reuses the cached certificate bytes.
    reused = ControlPlanePKI(pki_dir, 30, ("control-plane", "extra.internal"))
    assert reused.ca_cert_pem == rotated.ca_cert_pem
    assert cert_path.read_bytes() != b""
