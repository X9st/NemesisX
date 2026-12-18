"""In-memory registry of live runner sessions and received events.

The hub decouples the gRPC servicer from command dispatch and lets tests (and
later the REST/SSE layer) await runner events deterministically.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.gen.runner.v1 import runner_pb2


@dataclass(slots=True)
class RunnerConnection:
    """One live EstablishSession stream with its outbound command queue."""

    runner_id: str
    queue: asyncio.Queue[runner_pb2.ControlCommand] = field(default_factory=asyncio.Queue)


class RunnerSessionHub:
    """Tracks online runners and records telemetry/evidence for assertions."""

    def __init__(self) -> None:
        self._connections: dict[str, RunnerConnection] = {}
        self._condition = asyncio.Condition()
        self.heartbeats: list[tuple[str, runner_pb2.HeartbeatEvent]] = []
        self.traffic_batches: int = 0
        self.telemetry: list[runner_pb2.TrafficSummary] = []
        self.alerts: list[tuple[str, runner_pb2.GatewayAlertEvent]] = []
        self.task_completions: dict[str, runner_pb2.TaskCompletedEvent] = {}
        self.replay_results: dict[str, runner_pb2.ReplayResultEvent] = {}
        self.tool_output: list[runner_pb2.ToolOutputChunk] = []
        self.evidence_uploads: dict[str, dict[str, Any]] = {}
        self._task_engagements: dict[str, str] = {}

    # -- connection management -------------------------------------------
    async def register(self, runner_id: str) -> RunnerConnection:
        async with self._condition:
            connection = RunnerConnection(runner_id=runner_id)
            self._connections[runner_id] = connection
            self._condition.notify_all()
            return connection

    async def unregister(self, runner_id: str, connection: RunnerConnection) -> None:
        async with self._condition:
            if self._connections.get(runner_id) is connection:
                del self._connections[runner_id]
            self._condition.notify_all()

    def is_online(self, runner_id: str) -> bool:
        return runner_id in self._connections

    def online_runners(self) -> list[str]:
        return list(self._connections)

    async def wait_online(self, runner_id: str, timeout: float = 10.0) -> bool:
        async def _wait() -> None:
            async with self._condition:
                while runner_id not in self._connections:
                    await self._condition.wait()

        try:
            await asyncio.wait_for(_wait(), timeout)
            return True
        except TimeoutError:
            return False

    async def wait_until(self, predicate: Callable[[], bool], timeout: float = 10.0) -> bool:
        async def _wait() -> None:
            async with self._condition:
                while not predicate():
                    await self._condition.wait()

        try:
            await asyncio.wait_for(_wait(), timeout)
            return True
        except TimeoutError:
            return False

    async def send_command(
        self, runner_id: str, command: runner_pb2.ControlCommand
    ) -> bool:
        connection = self._connections.get(runner_id)
        if connection is None:
            return False
        await connection.queue.put(command)
        return True

    async def _notify(self) -> None:
        async with self._condition:
            self._condition.notify_all()

    # -- task correlation -------------------------------------------------
    def bind_task(self, task_id: str, engagement_id: str) -> None:
        """Remember which engagement a dispatched runner task belongs to."""
        if len(self._task_engagements) >= 5000:
            oldest = next(iter(self._task_engagements), None)
            if oldest is not None:
                self._task_engagements.pop(oldest, None)
        self._task_engagements[task_id] = str(engagement_id)

    def task_engagement(self, task_id: str) -> str | None:
        """Resolve the engagement id for a runner task (for event routing)."""
        return self._task_engagements.get(task_id)

    # -- event recording --------------------------------------------------
    async def record_heartbeat(
        self, runner_id: str, heartbeat: runner_pb2.HeartbeatEvent
    ) -> None:
        self.heartbeats.append((runner_id, heartbeat))
        await self._notify()

    async def record_telemetry(self, batch: runner_pb2.TrafficTelemetryBatch) -> None:
        self.traffic_batches += 1
        self.telemetry.extend(batch.items)
        await self._notify()

    async def record_alert(
        self, runner_id: str, alert: runner_pb2.GatewayAlertEvent
    ) -> None:
        self.alerts.append((runner_id, alert))
        await self._notify()

    async def record_task_completed(
        self, runner_id: str, event: runner_pb2.TaskCompletedEvent
    ) -> None:
        del runner_id
        self.task_completions[event.task_id] = event
        await self._notify()

    async def record_replay_result(
        self, runner_id: str, event: runner_pb2.ReplayResultEvent
    ) -> None:
        del runner_id
        self.replay_results[event.replay_id] = event
        await self._notify()

    async def record_tool_output(self, chunk: runner_pb2.ToolOutputChunk) -> None:
        self.tool_output.append(chunk)
        await self._notify()

    async def record_evidence(
        self,
        *,
        runner_id: str,
        engagement_id: str,
        evidence_id: str,
        content_type: str,
        object_key: str,
        sha256_hex: str,
        size: int,
    ) -> None:
        self.evidence_uploads[evidence_id] = {
            "runner_id": runner_id,
            "engagement_id": engagement_id,
            "evidence_id": evidence_id,
            "content_type": content_type,
            "object_key": object_key,
            "sha256": sha256_hex,
            "size": size,
        }
        await self._notify()
