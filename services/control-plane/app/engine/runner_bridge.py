"""Async runner command gateway used by the orchestrator and tools."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.ids import uuid7
from app.gen.runner.v1 import runner_pb2
from app.infra.runner_hub import RunnerSessionHub


class RunnerUnavailableError(RuntimeError):
    """No online runner matches the engagement's selector."""


class RunnerCommandTimeout(TimeoutError):
    """A dispatched command exceeded its per-step timeout (cancel was sent)."""


@dataclass(slots=True)
class ReplayOutcome:
    status_code: int
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""
    blocked: bool = False
    block_reason: str = ""
    duration_ms: int = 0
    evidence_sha256: str | None = None
    url: str = ""
    method: str = "GET"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status_code": self.status_code,
            "headers": self.headers,
            "body": self.body,
            "blocked": self.blocked,
            "block_reason": self.block_reason,
            "duration_ms": self.duration_ms,
            "evidence_sha256": self.evidence_sha256,
            "url": self.url,
            "method": self.method,
        }


@dataclass(slots=True)
class PlaybookOutcome:
    verdict: str
    reason: str = ""
    task_id: str = ""
    raw_result: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ToolOutcome:
    status: str
    exit_code: int = 0
    result_json: str = ""
    error_message: str = ""


class RunnerGateway(Protocol):
    """Abstraction over the gRPC RunnerControlService session hub."""

    async def select_runner(
        self, *, engagement_id: str, runner_selector: dict[str, str] | None = None
    ) -> str | None: ...

    async def replay_http(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        body: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> ReplayOutcome: ...

    async def execute_playbook(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        playbook_yaml: str,
        variables: dict[str, str] | None = None,
        timeout_seconds: float = 120.0,
    ) -> PlaybookOutcome: ...

    async def execute_tool(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        tool_name: str,
        arguments_json: str = "",
        timeout_seconds: float = 120.0,
    ) -> ToolOutcome: ...

    async def cancel_task(
        self, runner_id: str, task_id: str, reason: str = "cancelled"
    ) -> None: ...

    async def cancel_engagement(self, engagement_id: str, reason: str = "cancelled") -> int: ...


class HubRunnerGateway:
    """Dispatches commands over the in-process RunnerSessionHub (gRPC session)."""

    def __init__(
        self,
        hub: RunnerSessionHub,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        default_timeout: float = 120.0,
    ) -> None:
        self._hub = hub
        self._session_factory = session_factory
        self._default_timeout = default_timeout
        self._inflight: dict[str, set[tuple[str, str]]] = {}

    def _track(self, engagement_id: str, runner_id: str, task_id: str) -> None:
        self._inflight.setdefault(engagement_id, set()).add((runner_id, task_id))

    def _untrack(self, engagement_id: str, runner_id: str, task_id: str) -> None:
        tasks = self._inflight.get(engagement_id)
        if tasks is not None:
            tasks.discard((runner_id, task_id))
            if not tasks:
                self._inflight.pop(engagement_id, None)

    async def _pick_runner(self, runner_selector: dict[str, str] | None) -> str:
        online = self._hub.online_runners()
        if not online:
            raise RunnerUnavailableError("no online runner nodes are connected")
        if self._session_factory is None or not runner_selector:
            return online[0]
        from app.domain.models.infra import RunnerNode

        ids = []
        for runner_id in online:
            try:
                ids.append(uuid.UUID(runner_id))
            except ValueError:
                continue
        if not ids:
            return online[0]
        async with self._session_factory() as session:
            rows = (
                (await session.execute(select(RunnerNode).where(RunnerNode.id.in_(ids))))
                .scalars()
                .all()
            )
            matching = [
                str(row.id)
                for row in rows
                if all(row.labels.get(key) == value for key, value in runner_selector.items())
            ]
            if matching:
                return matching[0]
        raise RunnerUnavailableError(f"no online runner matches selector {runner_selector!r}")

    async def select_runner(
        self, *, engagement_id: str, runner_selector: dict[str, str] | None = None
    ) -> str | None:
        del engagement_id
        try:
            return await self._pick_runner(runner_selector)
        except RunnerUnavailableError:
            return None

    @staticmethod
    def _build_raw_request(
        method: str, url: str, headers: dict[str, str] | None, body: str | None
    ) -> tuple[bytes, str, str]:
        parsed = urlsplit(url)
        if not parsed.scheme or not parsed.hostname:
            raise ValueError(f"invalid target url {url!r}")
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        host_header = parsed.netloc
        body_bytes = (body or "").encode("utf-8")
        lines = [
            f"{method.upper()} {path} HTTP/1.1",
            f"Host: {host_header}",
        ]
        for key, value in (headers or {}).items():
            if key.lower() in {"host", "content-length"}:
                continue
            lines.append(f"{key}: {value}")
        if body_bytes:
            lines.append(f"Content-Length: {len(body_bytes)}")
        raw = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + body_bytes
        return raw, path, f"{parsed.scheme}://{host_header}{path}"

    async def replay_http(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        body: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> ReplayOutcome:
        runner_id = await self._pick_runner(None)
        raw_request, _path, full_url = self._build_raw_request(method, url, headers, body)
        task_id = str(uuid7())
        replay_id = str(uuid7())
        self._hub.bind_task(task_id, engagement_id)
        self._track(engagement_id, runner_id, task_id)
        command = runner_pb2.ControlCommand(
            command_id=str(uuid7()),
            engagement_id=engagement_id,
            replay_http=runner_pb2.ReplayHttpCommand(
                task_id=task_id,
                replay_id=replay_id,
                raw_request=raw_request,
                target_url=url,
                timeout_seconds=int(max(1, timeout_seconds)),
                checkpoint_node_id=checkpoint_node_id or "",
            ),
        )
        if not await self._hub.send_command(runner_id, command):
            self._untrack(engagement_id, runner_id, task_id)
            raise RunnerUnavailableError(f"runner {runner_id} went offline")
        timeout = max(timeout_seconds, 0.1) + 5.0
        await self._hub.wait_until(lambda: replay_id in self._hub.replay_results, timeout=timeout)
        event = self._hub.replay_results.get(replay_id)
        if event is None:
            await self.cancel_task(runner_id, task_id, "timeout")
            self._untrack(engagement_id, runner_id, task_id)
            raise RunnerCommandTimeout(f"replay http timed out after {timeout_seconds}s")
        self._untrack(engagement_id, runner_id, task_id)
        evidence_sha = None
        for record in reversed(self._hub.telemetry):
            if (
                record.checkpoint_node_id == (checkpoint_node_id or "")
                and record.url == full_url
                and record.status_code == event.status_code
                and record.evidence_sha256
            ):
                evidence_sha = record.evidence_sha256
                break
        return ReplayOutcome(
            status_code=int(event.status_code),
            headers=dict(event.headers),
            body=bytes(event.body).decode("utf-8", "replace"),
            blocked=bool(event.blocked),
            block_reason=str(event.block_reason),
            duration_ms=int(event.duration_ms),
            evidence_sha256=evidence_sha,
            url=full_url,
            method=method.upper(),
        )

    async def execute_playbook(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        playbook_yaml: str,
        variables: dict[str, str] | None = None,
        timeout_seconds: float = 120.0,
    ) -> PlaybookOutcome:
        runner_id = await self._pick_runner(None)
        task_id = str(uuid7())
        self._hub.bind_task(task_id, engagement_id)
        self._track(engagement_id, runner_id, task_id)
        command = runner_pb2.ControlCommand(
            command_id=str(uuid7()),
            engagement_id=engagement_id,
            execute_playbook=runner_pb2.ExecutePlaybookCommand(
                task_id=task_id,
                playbook_id=f"pb-{task_id[:8]}",
                playbook_yaml=playbook_yaml,
                variables=variables or {},
                timeout_seconds=int(max(1, timeout_seconds)),
                checkpoint_node_id=checkpoint_node_id or "",
            ),
        )
        if not await self._hub.send_command(runner_id, command):
            self._untrack(engagement_id, runner_id, task_id)
            raise RunnerUnavailableError(f"runner {runner_id} went offline")
        timeout = max(timeout_seconds, 0.1) + 5.0
        await self._hub.wait_until(lambda: task_id in self._hub.task_completions, timeout=timeout)
        event = self._hub.task_completions.get(task_id)
        if event is None:
            await self.cancel_task(runner_id, task_id, "timeout")
            self._untrack(engagement_id, runner_id, task_id)
            raise RunnerCommandTimeout(f"execute_playbook timed out after {timeout_seconds}s")
        self._untrack(engagement_id, runner_id, task_id)
        parsed: dict[str, Any] = {}
        if event.result_json:
            try:
                loaded = json.loads(event.result_json)
                if isinstance(loaded, dict):
                    parsed = loaded
            except json.JSONDecodeError:
                parsed = {}
        verdict = str(parsed.get("verdict") or "INCONCLUSIVE")
        reason = str(parsed.get("reason") or event.error_message or "")
        return PlaybookOutcome(verdict=verdict, reason=reason, task_id=task_id, raw_result=parsed)

    async def execute_tool(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        tool_name: str,
        arguments_json: str = "",
        timeout_seconds: float = 120.0,
    ) -> ToolOutcome:
        runner_id = await self._pick_runner(None)
        task_id = str(uuid7())
        self._hub.bind_task(task_id, engagement_id)
        self._track(engagement_id, runner_id, task_id)
        command = runner_pb2.ControlCommand(
            command_id=str(uuid7()),
            engagement_id=engagement_id,
            execute_tool=runner_pb2.ExecuteToolCommand(
                task_id=task_id,
                tool_name=tool_name,
                arguments_json=arguments_json,
                timeout_seconds=int(max(1, timeout_seconds)),
                checkpoint_node_id=checkpoint_node_id or "",
            ),
        )
        if not await self._hub.send_command(runner_id, command):
            self._untrack(engagement_id, runner_id, task_id)
            raise RunnerUnavailableError(f"runner {runner_id} went offline")
        timeout = max(timeout_seconds, 0.1) + 5.0
        await self._hub.wait_until(lambda: task_id in self._hub.task_completions, timeout=timeout)
        event = self._hub.task_completions.get(task_id)
        if event is None:
            await self.cancel_task(runner_id, task_id, "timeout")
            self._untrack(engagement_id, runner_id, task_id)
            raise RunnerCommandTimeout(f"execute_tool timed out after {timeout_seconds}s")
        self._untrack(engagement_id, runner_id, task_id)
        return ToolOutcome(
            status=runner_pb2.TaskStatus.Name(event.status),
            exit_code=int(event.exit_code),
            result_json=str(event.result_json),
            error_message=str(event.error_message),
        )

    async def cancel_task(self, runner_id: str, task_id: str, reason: str = "cancelled") -> None:
        command = runner_pb2.ControlCommand(
            command_id=str(uuid7()),
            cancel_task=runner_pb2.CancelTaskCommand(task_id=task_id, reason=reason),
        )
        await self._hub.send_command(runner_id, command)

    async def cancel_engagement(self, engagement_id: str, reason: str = "cancelled") -> int:
        tasks = list(self._inflight.get(engagement_id, set()))
        for runner_id, task_id in tasks:
            await self.cancel_task(runner_id, task_id, reason)
            self._untrack(engagement_id, runner_id, task_id)
        return len(tasks)


def body_digest(text: str) -> str:
    """Helper digest used when a replay outcome has no evidence checksum."""
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
