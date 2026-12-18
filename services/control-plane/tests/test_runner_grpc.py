"""Integration tests: runner gRPC enrollment, mTLS sessions and evidence upload."""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import grpc
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pki import ControlPlanePKI
from app.domain.enums import RunnerStatus
from app.domain.models.infra import RunnerBootstrapToken, RunnerNode
from app.domain.services.runner_token_service import create_bootstrap_token
from app.gen.runner.v1 import runner_pb2, runner_pb2_grpc
from app.infra.db import get_sessionmaker
from app.infra.evidence_store import evidence_object_key
from tests.grpc_helpers import enroll_runner, generate_key_and_csr, ssl_credentials


async def _load_node(runner_id: str) -> RunnerNode | None:
    async with get_sessionmaker()() as session:
        return await session.get(RunnerNode, uuid.UUID(runner_id))


async def _wait_node(
    runner_id: str, predicate: Any, timeout: float = 5.0
) -> RunnerNode | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        node = await _load_node(runner_id)
        if node is not None and predicate(node):
            return node
        await asyncio.sleep(0.05)
    return None


async def test_enroll_session_heartbeat_and_event_forwarding(
    grpc_env: SimpleNamespace,
) -> None:
    env = grpc_env
    runner_id, cert_pem, key_pem, response = await enroll_runner(
        env.endpoints.enrollment_address,
        env.pki.ca_cert_pem,
        env.token,
        runner_name="grpc-py-runner",
        labels={"zone": "intranet", "cap": "test"},
    )
    assert uuid.UUID(runner_id)
    assert response.control_plane_endpoint == env.endpoints.mtls_address
    assert response.cert_expires_at_ms > int(time.time() * 1000)
    assert "BEGIN CERTIFICATE" in response.client_cert_pem
    assert response.ca_cert_pem == env.pki.ca_cert_pem

    node = await _load_node(runner_id)
    assert node is not None
    assert node.name == "grpc-py-runner"
    assert node.labels == {"zone": "intranet", "cap": "test"}
    assert node.status is RunnerStatus.ONLINE
    assert node.cert_fingerprint and len(node.cert_fingerprint) == 64

    async with get_sessionmaker()() as session:
        token_row = await session.scalar(
            select(RunnerBootstrapToken).where(
                RunnerBootstrapToken.workspace_id == uuid.UUID(env.workspace_id),
                RunnerBootstrapToken.used_at.is_not(None),
            )
        )
        assert token_row is not None

    creds = ssl_credentials(
        env.pki.ca_cert_pem, cert_pem=cert_pem, key_pem=key_pem
    )
    now_ms = int(time.time() * 1000)
    events = [
        runner_pb2.RunnerEvent(
            runner_id=runner_id,
            timestamp_ms=now_ms,
            heartbeat=runner_pb2.HeartbeatEvent(
                runner_name="grpc-py-runner",
                labels={"zone": "intranet", "cap": "test"},
                cpu_percent=12.5,
                memory_percent=33.0,
                active_sandboxes=1,
                agent_version="0.2.0-test",
                gateway_addr="127.0.0.1:8080",
            ),
        ),
        runner_pb2.RunnerEvent(
            traffic_batch=runner_pb2.TrafficTelemetryBatch(
                items=[
                    runner_pb2.TrafficSummary(
                        engagement_id="eng-1",
                        checkpoint_node_id="cp-1",
                        method="GET",
                        url="https://target.test/",
                        status_code=200,
                        latency_ms=12,
                        response_bytes=128,
                        block_reason="OUT_OF_SCOPE",
                        evidence_sha256="a" * 64,
                    )
                ]
            )
        ),
        runner_pb2.RunnerEvent(
            gateway_alert=runner_pb2.GatewayAlertEvent(
                alert_type=runner_pb2.GATEWAY_ALERT_TYPE_WAF_DETECTED,
                engagement_id="eng-1",
                host="target.test",
                detail="cloudflare",
                metric_value=2.0,
                checkpoint_node_id="cp-1",
                timestamp_ms=now_ms,
            )
        ),
    ]

    async def event_stream() -> AsyncIterator[runner_pb2.RunnerEvent]:
        for event in events:
            yield event
        await asyncio.sleep(0.15)

    async with grpc.aio.secure_channel(env.endpoints.mtls_address, creds) as channel:
        stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
        call = stub.EstablishSession(event_stream())
        assert await env.hub.wait_online(runner_id, timeout=5)
        async for _ in call:
            pass

    assert await env.hub.wait_until(
        lambda: not env.hub.is_online(runner_id), timeout=5
    )
    assert env.hub.heartbeats
    assert env.hub.heartbeats[0][1].labels["zone"] == "intranet"
    assert env.hub.traffic_batches == 1
    assert len(env.hub.telemetry) == 1
    assert env.hub.telemetry[0].block_reason == "OUT_OF_SCOPE"
    assert env.hub.telemetry[0].evidence_sha256 == "a" * 64
    assert env.hub.alerts[0][1].alert_type == (
        runner_pb2.GATEWAY_ALERT_TYPE_WAF_DETECTED
    )
    assert env.hub.alerts[0][1].detail == "cloudflare"

    updated = await _wait_node(
        runner_id, lambda n: n.status is RunnerStatus.OFFLINE, timeout=5
    )
    assert updated is not None
    assert updated.last_heartbeat_at is not None
    assert updated.metrics["gateway_addr"] == "127.0.0.1:8080"
    assert updated.metrics["agent_version"] == "0.2.0-test"
    assert updated.metrics["active_sandboxes"] == 1


async def test_upload_evidence_chunks_checksum_and_storage(
    grpc_env: SimpleNamespace,
) -> None:
    env = grpc_env
    runner_id, cert_pem, key_pem, _ = await enroll_runner(
        env.endpoints.enrollment_address, env.pki.ca_cert_pem, env.token
    )
    creds = ssl_credentials(env.pki.ca_cert_pem, cert_pem=cert_pem, key_pem=key_pem)

    data = os.urandom(300_000)
    checksum = hashlib.sha256(data).hexdigest()
    evidence_id = f"ev-{uuid.uuid4()}"
    chunks = [(data[:200_000], False), (data[200_000:], True)]

    async def gen() -> AsyncIterator[runner_pb2.EvidenceChunk]:
        for index, (chunk, is_final) in enumerate(chunks):
            yield runner_pb2.EvidenceChunk(
                engagement_id="eng-upload",
                evidence_id=evidence_id,
                content_type="application/gzip+http",
                data=chunk,
                is_final=is_final,
                sha256_checksum=checksum if index == len(chunks) - 1 else "",
            )

    async with grpc.aio.secure_channel(env.endpoints.mtls_address, creds) as channel:
        stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
        response = await stub.UploadEvidence(gen())
        assert response.evidence_id == evidence_id
        expected_key = evidence_object_key("eng-upload", evidence_id)
        assert response.s3_object_key == expected_key

        upload = env.hub.evidence_uploads[evidence_id]
        assert upload["runner_id"] == runner_id
        assert upload["sha256"] == checksum
        assert upload["size"] == len(data)
        assert upload["content_type"] == "application/gzip+http"
        stored = await env.store.get(expected_key)
        assert stored == data

        # Checksum mismatch is rejected and nothing is recorded.
        bad_id = f"ev-bad-{uuid.uuid4()}"

        async def bad_gen() -> AsyncIterator[runner_pb2.EvidenceChunk]:
            yield runner_pb2.EvidenceChunk(
                engagement_id="eng-upload",
                evidence_id=bad_id,
                content_type="application/gzip+http",
                data=b"corrupted-bytes",
                is_final=True,
                sha256_checksum="0" * 64,
            )

        with pytest.raises(grpc.aio.AioRpcError) as exc_info:
            await stub.UploadEvidence(bad_gen())
        assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT
        assert "checksum" in exc_info.value.details().lower()
        assert bad_id not in env.hub.evidence_uploads

        # A stream that never sends a final chunk is rejected.
        no_final_id = f"ev-nofinal-{uuid.uuid4()}"

        async def no_final_gen() -> AsyncIterator[runner_pb2.EvidenceChunk]:
            yield runner_pb2.EvidenceChunk(
                engagement_id="eng-upload",
                evidence_id=no_final_id,
                data=b"partial",
                is_final=False,
            )

        with pytest.raises(grpc.aio.AioRpcError) as exc_info:
            await stub.UploadEvidence(no_final_gen())
        assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT
        assert no_final_id not in env.hub.evidence_uploads


async def test_enrollment_rejects_invalid_reused_and_expired_tokens(
    grpc_env: SimpleNamespace, db_session: AsyncSession
) -> None:
    env = grpc_env
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await enroll_runner(
            env.endpoints.enrollment_address, env.pki.ca_cert_pem, "wrong-token"
        )
    assert exc_info.value.code() == grpc.StatusCode.UNAUTHENTICATED

    # Successful enrollment consumes the token.
    await enroll_runner(
        env.endpoints.enrollment_address, env.pki.ca_cert_pem, env.token
    )
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await enroll_runner(
            env.endpoints.enrollment_address, env.pki.ca_cert_pem, env.token
        )
    assert exc_info.value.code() == grpc.StatusCode.UNAUTHENTICATED

    # Expired token is rejected.
    expired_token, expired_row = await create_bootstrap_token(
        db_session, workspace_id=uuid.UUID(env.workspace_id), ttl_minutes=10
    )
    expired_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await enroll_runner(
            env.endpoints.enrollment_address, env.pki.ca_cert_pem, expired_token
        )
    assert exc_info.value.code() == grpc.StatusCode.UNAUTHENTICATED


async def test_mtls_listener_rejects_missing_or_untrusted_client_cert(
    grpc_env: SimpleNamespace, tmp_path: Any
) -> None:
    env = grpc_env
    # Enrollment success is only needed to know a valid runner id.
    runner_id, cert_pem, key_pem, _ = await enroll_runner(
        env.endpoints.enrollment_address, env.pki.ca_cert_pem, env.token
    )

    async def empty_events() -> AsyncIterator[runner_pb2.RunnerEvent]:
        if False:  # pragma: no cover
            yield runner_pb2.RunnerEvent()
        await asyncio.sleep(0.05)

    # 1) No client certificate at all.
    async with grpc.aio.secure_channel(
        env.endpoints.mtls_address, ssl_credentials(env.pki.ca_cert_pem)
    ) as channel:
        stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
        with pytest.raises(grpc.aio.AioRpcError) as exc_info:
            call = stub.EstablishSession(empty_events())
            async for _ in call:
                pass
        assert exc_info.value.code() in {
            grpc.StatusCode.UNAUTHENTICATED,
            grpc.StatusCode.UNAVAILABLE,
        }

    # 2) Certificate signed by a foreign CA for the same runner id.
    rogue = ControlPlanePKI(str(tmp_path / "rogue-pki"), 30)
    rogue_key_pem, rogue_csr_pem = generate_key_and_csr(runner_id)
    rogue_issued = rogue.sign_runner_csr(rogue_csr_pem, runner_id)
    rogue_creds = ssl_credentials(
        env.pki.ca_cert_pem,
        cert_pem=rogue_issued.cert_pem,
        key_pem=rogue_key_pem,
    )
    async with grpc.aio.secure_channel(
        env.endpoints.mtls_address, rogue_creds
    ) as channel:
        stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
        with pytest.raises(grpc.aio.AioRpcError) as exc_info:
            call = stub.EstablishSession(empty_events())
            async for _ in call:
                pass
        assert exc_info.value.code() in {
            grpc.StatusCode.UNAUTHENTICATED,
            grpc.StatusCode.UNAVAILABLE,
        }
    assert cert_pem and key_pem
