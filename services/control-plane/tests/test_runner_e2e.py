"""End-to-end smoke test: Python Control Plane <-> real Go nemesis-node.

Flow under test:
1. Go node boots, generates its gateway CA, connects to the enrollment listener
   with the one-time bootstrap token and receives a client certificate.
2. It reconnects to the advertised mTLS endpoint, opens EstablishSession and
   sends heartbeats (labels + gateway address) that land in runner_nodes.
3. Control plane pushes SyncPolicyCommand(ACTIVE_VERIFY, allow 127.0.0.1/32)
   and ReplayHttpCommand; the node proxies the request through its real
   SafetyGateway, returns ReplayResultEvent, streams TrafficTelemetryBatch and
   UploadEvidence (gzip capsule stored with matching SHA-256).
4. Control plane pushes SyncPolicyCommand(READ_ONLY); a POST replay is then
   blocked with 403 READ_ONLY_BLOCKED without touching the target.
"""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import hashlib
import os
import socket
import threading
import time
import urllib.request
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from app.domain.enums import RunnerStatus
from app.domain.models.infra import RunnerNode
from app.gen.runner.v1 import runner_pb2
from app.infra.db import get_sessionmaker


def _node_binary() -> Path:
    candidates: list[Path] = []
    override = os.environ.get("NEMESIS_NODE_BIN")
    if override:
        candidates.append(Path(override))
    bin_dir = Path(__file__).resolve().parents[2] / "execution-node" / "bin"
    candidates.extend([bin_dir / "nemesis-node.exe", bin_dir / "nemesis-node"])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    pytest.skip(
        "nemesis-node binary not built; run: cd services/execution-node && "
        "go build -o bin/nemesis-node ./cmd/nemesis-node"
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _TargetState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.hits: list[tuple[str, str]] = []


def _start_target() -> tuple[ThreadingHTTPServer, _TargetState, int]:
    state = _TargetState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            del args

        def _record(self) -> None:
            with state.lock:
                state.hits.append((self.command, self.path))

        def _json(self, status: int, payload: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:  # noqa: N802
            self._record()
            if self.path == "/api/v1/orders/10086":
                self._json(200, b'{"data":{"owner_phone":"13800000000"}}')
            else:
                self._json(404, b'{"error":"not found"}')

        def do_POST(self) -> None:  # noqa: N802
            self._record()
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            self._json(200, b'{"ok":true}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, state, int(server.server_address[1])


async def _read_output(stream: asyncio.StreamReader, sink: deque[str]) -> None:
    while True:
        line = await stream.readline()
        if not line:
            return
        sink.append(line.decode("utf-8", "replace").rstrip())


async def _db_node(runner_id: str) -> RunnerNode | None:
    async with get_sessionmaker()() as session:
        return await session.get(RunnerNode, uuid.UUID(runner_id))


async def _wait_node(
    runner_id: str, predicate: Any, timeout: float = 10.0
) -> RunnerNode | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        node = await _db_node(runner_id)
        if node is not None and predicate(node):
            return node
        await asyncio.sleep(0.1)
    return None


async def _sync_policy(
    hub: Any,
    runner_id: str,
    *,
    mode: int,
    version: int,
    engagement_id: str = "eng-e2e",
) -> None:
    command = runner_pb2.ControlCommand(
        command_id=f"sync-{uuid.uuid4().hex[:8]}",
        engagement_id=engagement_id,
        sync_policy=runner_pb2.SyncPolicyCommand(
            engagement_id=engagement_id,
            operation_mode=mode,
            scope_rules=[
                runner_pb2.ScopeRule(
                    rule_id="allow-loopback",
                    effect=runner_pb2.SCOPE_RULE_EFFECT_ALLOW,
                    match_type=runner_pb2.SCOPE_MATCH_TYPE_CIDR,
                    pattern="127.0.0.1/32",
                )
            ],
            safety_policy=runner_pb2.SafetyPolicy(
                max_qps=100.0,
                breaker_error_rate_threshold=0.8,
                breaker_window_seconds=10,
                max_evidence_body_bytes=10 * 1024 * 1024,
            ),
            policy_version=version,
        ),
    )
    assert await hub.send_command(runner_id, command)


async def _replay(
    hub: Any,
    runner_id: str,
    *,
    engagement_id: str,
    target_port: int,
    method: str,
    path: str,
    body: bytes = b"",
    checkpoint: str = "cp-e2e-1",
    timeout: float = 4.0,
) -> Any:
    replay_id = f"replay-{uuid.uuid4().hex[:10]}"
    raw = (
        f"{method} {path} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{target_port}\r\n"
        "User-Agent: nemesis-e2e\r\n"
    )
    if body:
        raw += (
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
        )
    raw += "\r\n"
    raw_bytes = raw.encode("ascii") + body
    command = runner_pb2.ControlCommand(
        command_id=f"cmd-{replay_id}",
        engagement_id=engagement_id,
        replay_http=runner_pb2.ReplayHttpCommand(
            task_id=f"task-{replay_id}",
            replay_id=replay_id,
            raw_request=raw_bytes,
            target_url=f"http://127.0.0.1:{target_port}",
            timeout_seconds=10,
            checkpoint_node_id=checkpoint,
        ),
    )
    if not await hub.send_command(runner_id, command):
        return None
    if not await hub.wait_until(
        lambda rid=replay_id: rid in hub.replay_results, timeout=timeout
    ):
        return None
    return hub.replay_results[replay_id]


async def _http_get(url: str) -> str:
    def _fetch() -> str:
        with urllib.request.urlopen(url, timeout=3) as response:
            return str(response.status) + " " + response.read().decode("utf-8")

    return await asyncio.to_thread(_fetch)


async def test_go_runner_e2e_mtls_replay_telemetry_evidence(
    grpc_env: Any, tmp_path: Path
) -> None:
    env = grpc_env
    binary = _node_binary()
    target_server, target_state, target_port = _start_target()
    gateway_port = _free_port()
    health_port = _free_port()
    ca_file = tmp_path / "control-plane-ca.pem"
    ca_file.write_text(env.pki.ca_cert_pem, encoding="ascii")
    state_dir = tmp_path / "node-state"

    command = [
        str(binary),
        "--mode", "all",
        "--health-addr", f"127.0.0.1:{health_port}",
        "--control-plane-addr", env.endpoints.enrollment_address,
        "--ca-cert", str(ca_file),
        "--state-dir", str(state_dir),
        "--bootstrap-token", env.token,
        "--runner-name", "go-e2e",
        "--labels", "zone=intranet,cap=test",
        "--heartbeat-interval", "150ms",
        "--gateway-addr", f"127.0.0.1:{gateway_port}",
    ]
    proc = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    assert proc.stdout is not None
    logs: deque[str] = deque(maxlen=120)
    reader = asyncio.create_task(_read_output(proc.stdout, logs))
    runner_id = ""
    try:
        online = await env.hub.wait_until(
            lambda: len(env.hub.online_runners()) == 1, timeout=20
        )
        assert online, "go runner never came online:\n" + "\n".join(logs)
        runner_id = env.hub.online_runners()[0]

        node = await _wait_node(
            runner_id,
            lambda n: n.last_heartbeat_at is not None
            and n.status is RunnerStatus.ONLINE,
            timeout=10,
        )
        assert node is not None, "heartbeat was not persisted:\n" + "\n".join(logs)
        assert node.name == "go-e2e"
        assert node.labels == {"zone": "intranet", "cap": "test"}
        assert node.metrics.get("gateway_addr") == f"127.0.0.1:{gateway_port}"
        assert node.metrics.get("agent_version") == "0.1.0"
        assert node.cert_fingerprint and len(node.cert_fingerprint) == 64

        assert (state_dir / "runner.key").exists()
        assert (state_dir / "runner.crt").exists()
        assert (state_dir / "runner.json").exists()
        assert (state_dir / "gateway-ca.crt").exists()

        health = await _http_get(f"http://127.0.0.1:{health_port}/healthz")
        assert health.startswith("200") and '"service":"nemesisx-node"' in health

        # --- Phase 1: ACTIVE_VERIFY allows the local target -----------------
        await _sync_policy(
            env.hub,
            runner_id,
            mode=runner_pb2.OPERATION_MODE_ACTIVE_VERIFY,
            version=1,
        )
        result: Any = None
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            result = await _replay(
                env.hub,
                runner_id,
                engagement_id="eng-e2e",
                target_port=target_port,
                method="GET",
                path="/api/v1/orders/10086",
                checkpoint="cp-e2e-1",
            )
            if result is not None and not (
                result.blocked and result.block_reason == "NO_POLICY"
            ):
                break
            await asyncio.sleep(0.15)
        assert result is not None, "no replay result:\n" + "\n".join(logs)
        assert not result.blocked, (
            f"unexpected block {result.block_reason}:\n" + "\n".join(logs)
        )
        assert result.status_code == 200
        assert b"13800000000" in result.body
        assert result.engagement_id == "eng-e2e"
        assert result.checkpoint_node_id == "cp-e2e-1"
        assert result.headers.get("Content-Type", "").startswith("application/json")
        assert result.duration_ms >= 0

        # Telemetry batch arrives over the same gRPC session.
        telemetry_ok = await env.hub.wait_until(
            lambda: any(
                t.engagement_id == "eng-e2e"
                and t.status_code == 200
                and t.url.endswith("/api/v1/orders/10086")
                for t in env.hub.telemetry
            ),
            timeout=6,
        )
        assert telemetry_ok, "traffic telemetry missing:\n" + "\n".join(logs)
        record = next(
            t
            for t in env.hub.telemetry
            if t.engagement_id == "eng-e2e"
            and t.status_code == 200
            and t.url.endswith("/api/v1/orders/10086")
        )
        assert record.checkpoint_node_id == "cp-e2e-1"
        assert record.method == "GET"
        assert record.block_reason == ""
        assert record.evidence_sha256

        evidence_ok = await env.hub.wait_until(
            lambda: bool(env.hub.evidence_uploads), timeout=6
        )
        assert evidence_ok, "evidence upload missing:\n" + "\n".join(logs)
        upload = next(iter(env.hub.evidence_uploads.values()))
        assert upload["engagement_id"] == "eng-e2e"
        assert upload["sha256"] == record.evidence_sha256
        stored = await env.store.get(upload["object_key"])
        assert hashlib.sha256(stored).hexdigest() == record.evidence_sha256
        evidence_text = gzip.decompress(stored).decode("utf-8", "replace")
        assert "GET /api/v1/orders/10086 HTTP/1.1" in evidence_text
        assert "13800000000" in evidence_text

        # --- Phase 2: READ_ONLY blocks POST without touching the target -----
        await _sync_policy(
            env.hub,
            runner_id,
            mode=runner_pb2.OPERATION_MODE_READ_ONLY,
            version=2,
        )
        blocked_result: Any = None
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            with target_state.lock:
                hits_before = len(target_state.hits)
            candidate = await _replay(
                env.hub,
                runner_id,
                engagement_id="eng-e2e",
                target_port=target_port,
                method="POST",
                path="/api/v1/orders",
                body=b'{"a":1}',
                checkpoint="cp-e2e-2",
            )
            if (
                candidate is not None
                and candidate.blocked
                and candidate.block_reason == "READ_ONLY_BLOCKED"
            ):
                with target_state.lock:
                    hits_after = len(target_state.hits)
                assert hits_after == hits_before, "blocked POST reached the target"
                blocked_result = candidate
                break
            await asyncio.sleep(0.15)
        assert blocked_result is not None, (
            "READ_ONLY policy did not block POST:\n" + "\n".join(logs)
        )
        assert blocked_result.status_code == 403

        blocked_telemetry_ok = await env.hub.wait_until(
            lambda: any(
                t.block_reason == "READ_ONLY_BLOCKED"
                and t.checkpoint_node_id == "cp-e2e-2"
                for t in env.hub.telemetry
            ),
            timeout=6,
        )
        assert blocked_telemetry_ok, "blocked telemetry missing:\n" + "\n".join(logs)
    finally:
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except TimeoutError:  # pragma: no cover
                proc.kill()
                await proc.wait()
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await reader
        target_server.shutdown()
        target_server.server_close()

    assert runner_id, "runner never registered"
    went_offline = await env.hub.wait_until(
        lambda: not env.hub.is_online(runner_id), timeout=20
    )
    assert went_offline, "runner session was not closed after disconnect"
    offline = await _wait_node(
        runner_id, lambda n: n.status is RunnerStatus.OFFLINE, timeout=10
    )
    assert offline is not None, "runner was not marked OFFLINE after disconnect"
