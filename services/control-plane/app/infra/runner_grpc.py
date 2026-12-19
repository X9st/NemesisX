"""gRPC RunnerControlService: enrollment, mTLS session and evidence upload."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import grpc
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.ids import uuid7
from app.core.pki import ControlPlanePKI
from app.domain.enums import RunnerStatus
from app.domain.models.infra import RunnerBootstrapToken, RunnerNode
from app.events import (
    EVENT_GATEWAY_ALERT,
    EVENT_TOOL_OUTPUT_CHUNK,
    EVENT_TRAFFIC_TELEMETRY,
    EventBus,
)
from app.gen.runner.v1 import runner_pb2, runner_pb2_grpc
from app.infra.evidence_store import EvidenceStore, evidence_object_key
from app.infra.runner_hub import RunnerConnection, RunnerSessionHub

logger = logging.getLogger(__name__)

type _ServicerContext = grpc.aio.ServicerContext[Any, Any]

MAX_EVIDENCE_BYTES = 64 * 1024 * 1024
_GRPC_OPTIONS: list[tuple[str, Any]] = [
    ("grpc.max_send_message_length", 16 * 1024 * 1024),
    ("grpc.max_receive_message_length", 16 * 1024 * 1024),
    # Detect dead runner nodes promptly: server sends HTTP/2 PING when idle.
    ("grpc.keepalive_time_ms", 2000),
    ("grpc.keepalive_timeout_ms", 2000),
    ("grpc.http2.min_ping_interval_without_data_ms", 1000),
    ("grpc.http2.max_pings_without_data", 0),
]


@dataclass(frozen=True, slots=True)
class PeerIdentity:
    """Identity extracted from the verified mTLS client certificate."""

    runner_id: str
    fingerprint_sha256: str


def _auth_first(context: _ServicerContext, key: str) -> bytes | None:
    try:
        auth = context.auth_context()
    except Exception:  # pragma: no cover - defensive against transport errors
        return None
    if not auth:
        return None
    values: Any = auth.get(key)
    if values is None:
        for raw_key, raw_values in auth.items():
            decoded = (
                raw_key.decode("utf-8", "ignore")
                if isinstance(raw_key, (bytes, bytearray))
                else str(raw_key)
            )
            if decoded == key:
                values = raw_values
                break
    if not values:
        return None
    first = values[0]
    if isinstance(first, (bytes, bytearray)):
        return bytes(first)
    return str(first).encode("utf-8")


def peer_identity(context: _ServicerContext) -> PeerIdentity | None:
    """Parse the peer certificate populated by the mTLS TLS stack."""
    raw_cert = _auth_first(context, "x509_pem_cert")
    if not raw_cert:
        return None
    try:
        cert = x509.load_pem_x509_certificate(raw_cert)
        common_names = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if not common_names:
            return None
        runner_id = str(common_names[0].value)
        uuid.UUID(runner_id)
        return PeerIdentity(
            runner_id=runner_id,
            fingerprint_sha256=cert.fingerprint(hashes.SHA256()).hex(),
        )
    except (ValueError, TypeError):
        return None


class RunnerControlServicer(runner_pb2_grpc.RunnerControlServiceServicer):  # type: ignore[misc]
    """Implements EnrollRunner, EstablishSession and UploadEvidence."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        pki: ControlPlanePKI,
        hub: RunnerSessionHub,
        evidence_store: EvidenceStore,
        mtls_endpoint: str,
        events: EventBus | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._pki = pki
        self._hub = hub
        self._evidence_store = evidence_store
        self._mtls_endpoint = mtls_endpoint
        self._events = events

    # -- enrollment -------------------------------------------------------
    async def EnrollRunner(self, request: Any, context: _ServicerContext) -> Any:
        token = str(request.bootstrap_token).strip()
        if not token:
            await context.abort(grpc.StatusCode.UNAUTHENTICATED, "bootstrap token is required")
            raise AssertionError("unreachable")
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        runner_name = str(request.runner_name).strip() or "nemesis-runner"
        labels = {str(k): str(v) for k, v in dict(request.labels).items()}

        async with self._session_factory() as session:
            row = await session.scalar(
                select(RunnerBootstrapToken)
                .where(RunnerBootstrapToken.token_hash == token_hash)
                .with_for_update()
            )
            now = datetime.now(UTC)
            if row is None or row.used_at is not None or row.expires_at <= now:
                await context.abort(
                    grpc.StatusCode.UNAUTHENTICATED, "invalid or expired bootstrap token"
                )
                raise AssertionError("unreachable")

            effective_labels = {
                str(k): str(v) for k, v in dict(row.preset_labels or {}).items()
            }
            effective_labels.update(labels)
            labels = effective_labels

            runner_id = str(uuid7())
            try:
                issued = self._pki.sign_runner_csr(str(request.csr_pem), runner_id)
            except ValueError as exc:
                await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
                raise AssertionError("unreachable") from exc

            row.used_at = now
            node = RunnerNode(
                id=uuid.UUID(runner_id),
                workspace_id=row.workspace_id,
                name=runner_name,
                labels=labels,
                status=RunnerStatus.ONLINE,
                cert_fingerprint=issued.fingerprint_sha256,
                metrics={"agent_version": str(request.agent_version)},
            )
            session.add(node)
            await session.commit()

        logger.info("runner enrolled: %s (%s)", runner_id, runner_name)
        return runner_pb2.EnrollRunnerResponse(
            runner_id=runner_id,
            client_cert_pem=issued.cert_pem,
            ca_cert_pem=self._pki.ca_cert_pem,
            cert_expires_at_ms=issued.expires_at_ms,
            control_plane_endpoint=self._mtls_endpoint,
        )

    # -- session ----------------------------------------------------------
    async def _require_runner(self, context: _ServicerContext) -> PeerIdentity:
        identity = peer_identity(context)
        if identity is None:
            await context.abort(
                grpc.StatusCode.UNAUTHENTICATED, "client certificate is required"
            )
            raise AssertionError("unreachable")
        async with self._session_factory() as session:
            node = await session.get(RunnerNode, uuid.UUID(identity.runner_id))
            if node is None or (
                node.cert_fingerprint and node.cert_fingerprint != identity.fingerprint_sha256
            ):
                await context.abort(
                    grpc.StatusCode.UNAUTHENTICATED, "unknown runner certificate"
                )
                raise AssertionError("unreachable")
        return identity

    async def _mark_status(self, runner_id: str, status: RunnerStatus) -> None:
        try:
            async with self._session_factory() as session:
                node = await session.get(RunnerNode, uuid.UUID(runner_id))
                if node is not None:
                    node.status = status
                    await session.commit()
        except Exception:  # pragma: no cover - best effort status updates
            logger.warning("failed to update runner status for %s", runner_id, exc_info=True)

    async def _update_heartbeat(self, runner_id: str, heartbeat: Any) -> None:
        try:
            async with self._session_factory() as session:
                node = await session.get(RunnerNode, uuid.UUID(runner_id))
                if node is None:
                    return
                # Labels are managed in the control plane (enrollment presets and
                # manual edits); heartbeats only refresh runtime telemetry/status.
                node.metrics = {
                    "cpu_percent": float(heartbeat.cpu_percent),
                    "memory_percent": float(heartbeat.memory_percent),
                    "active_sandboxes": int(heartbeat.active_sandboxes),
                    "agent_version": str(heartbeat.agent_version),
                    "gateway_addr": str(heartbeat.gateway_addr),
                }
                node.status = RunnerStatus.ONLINE
                node.last_heartbeat_at = datetime.now(UTC)
                await session.commit()
        except Exception:  # pragma: no cover - do not kill the stream on DB hiccups
            logger.warning("failed to persist heartbeat for %s", runner_id, exc_info=True)

    async def _handle_event(self, runner_id: str, event: Any) -> None:
        payload = event.WhichOneof("payload")
        if payload == "heartbeat":
            await self._hub.record_heartbeat(runner_id, event.heartbeat)
            await self._update_heartbeat(runner_id, event.heartbeat)
        elif payload == "traffic_batch":
            await self._hub.record_telemetry(event.traffic_batch)
            if self._events is not None:
                for item in event.traffic_batch.items:
                    if not item.engagement_id:
                        continue
                    await self._events.publish(
                        item.engagement_id,
                        EVENT_TRAFFIC_TELEMETRY,
                        {
                            "method": item.method,
                            "url": item.url,
                            "status_code": int(item.status_code),
                            "latency_ms": int(item.latency_ms),
                            "response_bytes": int(item.response_bytes),
                            "block_reason": item.block_reason,
                            "evidence_sha256": item.evidence_sha256,
                            "checkpoint_node_id": item.checkpoint_node_id,
                        },
                    )
        elif payload == "gateway_alert":
            alert = event.gateway_alert
            await self._hub.record_alert(runner_id, alert)
            if self._events is not None and alert.engagement_id:
                await self._events.publish(
                    alert.engagement_id,
                    EVENT_GATEWAY_ALERT,
                    {
                        "alert_type": runner_pb2.GatewayAlertType.Name(alert.alert_type),
                        "host": alert.host,
                        "detail": alert.detail,
                        "metric_value": float(alert.metric_value),
                        "checkpoint_node_id": alert.checkpoint_node_id,
                        "runner_id": runner_id,
                        "timestamp_ms": int(alert.timestamp_ms),
                    },
                )
        elif payload == "task_completed":
            await self._hub.record_task_completed(runner_id, event.task_completed)
        elif payload == "replay_result":
            await self._hub.record_replay_result(runner_id, event.replay_result)
        elif payload == "tool_output":
            chunk = event.tool_output
            await self._hub.record_tool_output(chunk)
            if self._events is not None:
                engagement_id = self._hub.task_engagement(chunk.task_id)
                if engagement_id:
                    await self._events.publish(
                        engagement_id,
                        EVENT_TOOL_OUTPUT_CHUNK,
                        {
                            "task_id": chunk.task_id,
                            "stream": chunk.stream,
                            "text": chunk.text,
                            "seq": int(chunk.seq),
                        },
                    )

    async def EstablishSession(
        self, request_iterator: Any, context: _ServicerContext
    ) -> None:
        identity = await self._require_runner(context)
        runner_id = identity.runner_id
        connection: RunnerConnection = await self._hub.register(runner_id)
        await self._mark_status(runner_id, RunnerStatus.ONLINE)
        logger.info("runner session established: %s", runner_id)

        async def sender() -> None:
            try:
                while True:
                    command = await connection.queue.get()
                    if command is None:
                        return
                    await context.write(command)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # stream closed by the peer
                logger.info("runner command sender stopped for %s: %s", runner_id, exc)

        sender_task = asyncio.create_task(sender())
        try:
            async for event in request_iterator:
                await self._handle_event(runner_id, event)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("runner session error for %s", runner_id)
        finally:
            sender_task.cancel()
            with contextlib.suppress(BaseException):
                await sender_task
            with contextlib.suppress(BaseException):
                await self._hub.unregister(runner_id, connection)
            # The stream task may already be cancelled by gRPC; shield the
            # status update so OFFLINE is still persisted in the background.
            try:
                await asyncio.shield(self._mark_status(runner_id, RunnerStatus.OFFLINE))
            except asyncio.CancelledError:
                pass
            logger.info("runner session closed: %s", runner_id)

    # -- evidence upload --------------------------------------------------
    async def UploadEvidence(
        self, request_iterator: Any, context: _ServicerContext
    ) -> Any:
        identity = await self._require_runner(context)
        buffers: dict[str, bytearray] = {}
        metadata: dict[str, tuple[str, str]] = {}
        last_response: Any = None

        async for chunk in request_iterator:
            evidence_id = str(chunk.evidence_id).strip()
            engagement_id = str(chunk.engagement_id).strip()
            if not evidence_id or not engagement_id:
                await context.abort(
                    grpc.StatusCode.INVALID_ARGUMENT,
                    "engagement_id and evidence_id are required on every chunk",
                )
                raise AssertionError("unreachable")
            if not chunk.is_final and len(chunk.data) > 1024 * 1024:
                await context.abort(
                    grpc.StatusCode.INVALID_ARGUMENT, "evidence chunk exceeds 1 MiB"
                )
                raise AssertionError("unreachable")
            buffer = buffers.setdefault(evidence_id, bytearray())
            metadata.setdefault(
                evidence_id,
                (engagement_id, str(chunk.content_type) or "application/octet-stream"),
            )
            buffer.extend(chunk.data)
            if len(buffer) > MAX_EVIDENCE_BYTES:
                await context.abort(
                    grpc.StatusCode.RESOURCE_EXHAUSTED,
                    "evidence capsule exceeds 64 MiB limit",
                )
                raise AssertionError("unreachable")
            if not chunk.is_final:
                continue

            expected = str(chunk.sha256_checksum).strip().lower()
            if not expected:
                await context.abort(
                    grpc.StatusCode.INVALID_ARGUMENT,
                    "final evidence chunk must carry sha256_checksum",
                )
                raise AssertionError("unreachable")
            data = bytes(buffer)
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected:
                await context.abort(
                    grpc.StatusCode.INVALID_ARGUMENT,
                    f"sha256 checksum mismatch: expected {expected}, got {actual}",
                )
                raise AssertionError("unreachable")

            stored_engagement, content_type = metadata[evidence_id]
            object_key = evidence_object_key(stored_engagement, evidence_id)
            await self._evidence_store.put(object_key, data, content_type, actual)
            await self._hub.record_evidence(
                runner_id=identity.runner_id,
                engagement_id=stored_engagement,
                evidence_id=evidence_id,
                content_type=content_type,
                object_key=object_key,
                sha256_hex=actual,
                size=len(data),
            )
            last_response = runner_pb2.UploadEvidenceResponse(
                evidence_id=evidence_id, s3_object_key=object_key
            )
            del buffers[evidence_id]
            del metadata[evidence_id]

        if last_response is None:
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "evidence stream ended without a final chunk",
            )
            raise AssertionError("unreachable")
        return last_response


@dataclass(slots=True)
class GrpcEndpoints:
    """Running enrollment (TLS) and session/upload (mTLS) gRPC servers."""

    servicer: RunnerControlServicer
    enrollment_server: grpc.aio.Server
    mtls_server: grpc.aio.Server
    enrollment_address: str
    mtls_address: str

    async def stop(self, grace: float | None = 1.0) -> None:
        await self.enrollment_server.stop(grace)
        await self.mtls_server.stop(grace)


async def start_control_plane_grpc(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    pki: ControlPlanePKI,
    hub: RunnerSessionHub,
    evidence_store: EvidenceStore,
    host: str = "127.0.0.1",
    enrollment_port: int = 0,
    mtls_port: int = 0,
    events: EventBus | None = None,
    advertise_host: str | None = None,
) -> GrpcEndpoints:
    """Start the enrollment listener and the mTLS listener.

    The mTLS listener is bound first so its actual port can be advertised as
    ``control_plane_endpoint`` in EnrollRunnerResponse.
    """
    mtls_server = grpc.aio.server(options=_GRPC_OPTIONS)
    bound_mtls = mtls_server.add_secure_port(
        f"{host}:{mtls_port}", pki.server_credentials(require_client_auth=True)
    )
    if not bound_mtls:
        raise RuntimeError("failed to bind mTLS gRPC port")
    advertised_host = (advertise_host or host).strip() or host
    mtls_address = f"{advertised_host}:{bound_mtls}"

    servicer = RunnerControlServicer(
        session_factory=session_factory,
        pki=pki,
        hub=hub,
        evidence_store=evidence_store,
        mtls_endpoint=mtls_address,
        events=events,
    )
    runner_pb2_grpc.add_RunnerControlServiceServicer_to_server(servicer, mtls_server)

    enrollment_server = grpc.aio.server(options=_GRPC_OPTIONS)
    bound_enroll = enrollment_server.add_secure_port(
        f"{host}:{enrollment_port}", pki.server_credentials(require_client_auth=False)
    )
    if not bound_enroll:
        raise RuntimeError("failed to bind enrollment gRPC port")
    runner_pb2_grpc.add_RunnerControlServiceServicer_to_server(servicer, enrollment_server)

    await enrollment_server.start()
    await mtls_server.start()
    return GrpcEndpoints(
        servicer=servicer,
        enrollment_server=enrollment_server,
        mtls_server=mtls_server,
        enrollment_address=f"{host}:{bound_enroll}",
        mtls_address=mtls_address,
    )
