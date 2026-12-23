"""Async runner command gateway used by the orchestrator and tools."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.ids import uuid7
from app.domain.enums import OperationMode, ScopeMatchType, ScopeRuleEffect
from app.domain.models.engagement import Engagement
from app.domain.services.scope_service import ensure_engagement_scope_rules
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
    evidence_object_key: str | None = None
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
            "evidence_object_key": self.evidence_object_key,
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

    async def evidence_object_key(
        self, *, engagement_id: str, sha256: str
    ) -> str | None: ...


_MATCH_TYPE_TO_PROTO = {
    ScopeMatchType.CIDR.value: runner_pb2.SCOPE_MATCH_TYPE_CIDR,
    ScopeMatchType.DOMAIN_WILDCARD.value: runner_pb2.SCOPE_MATCH_TYPE_DOMAIN_WILDCARD,
    ScopeMatchType.URL_REGEX.value: runner_pb2.SCOPE_MATCH_TYPE_URL_REGEX,
    ScopeMatchType.PORT_RANGE.value: runner_pb2.SCOPE_MATCH_TYPE_PORT_RANGE,
}


def _positive_float(value: object, default: float) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)) and float(value) > 0:
        return float(value)
    return default


def _positive_int(value: object, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int) and value > 0:
        return value
    return default


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        str(item)
        for item in value
        if isinstance(item, (str, int, float)) and str(item).strip()
    ]


def build_sync_policy_command(
    engagement: Engagement, rules: list[object]
) -> runner_pb2.ControlCommand:
    """Build the SyncPolicyCommand that pushes scope/mode/limits to a runner."""
    safety = engagement.safety_policy if isinstance(engagement.safety_policy, dict) else {}
    mode = (
        runner_pb2.OPERATION_MODE_ACTIVE_VERIFY
        if engagement.operation_mode is OperationMode.ACTIVE_VERIFY
        else runner_pb2.OPERATION_MODE_READ_ONLY
    )
    scope_rules: list[runner_pb2.ScopeRule] = []
    for raw_rule in rules:
        rule_id = str(getattr(raw_rule, "id", "") or "")
        if not rule_id:
            continue
        effect_value = getattr(raw_rule, "rule_effect", ScopeRuleEffect.ALLOW)
        effect_enum = getattr(effect_value, "value", str(effect_value))
        match_value = getattr(raw_rule, "match_type", ScopeMatchType.DOMAIN_WILDCARD)
        match_enum = getattr(match_value, "value", str(match_value))
        scope_rules.append(
            runner_pb2.ScopeRule(
                rule_id=rule_id,
                effect=(
                    runner_pb2.SCOPE_RULE_EFFECT_DENY
                    if str(effect_enum).upper() == "DENY"
                    else runner_pb2.SCOPE_RULE_EFFECT_ALLOW
                ),
                match_type=_MATCH_TYPE_TO_PROTO.get(
                    str(match_enum), runner_pb2.SCOPE_MATCH_TYPE_UNSPECIFIED
                ),
                pattern=str(getattr(raw_rule, "pattern", "") or ""),
                priority=int(getattr(raw_rule, "priority", 0) or 0),
            )
        )
    return runner_pb2.ControlCommand(
        command_id=str(uuid7()),
        engagement_id=str(engagement.id),
        sync_policy=runner_pb2.SyncPolicyCommand(
            engagement_id=str(engagement.id),
            operation_mode=mode,
            scope_rules=scope_rules,
            safety_policy=runner_pb2.SafetyPolicy(
                max_qps=_positive_float(safety.get("max_qps"), 10.0),
                breaker_error_rate_threshold=_positive_float(
                    safety.get("breaker_error_rate_threshold"), 0.3
                ),
                breaker_window_seconds=_positive_int(
                    safety.get("breaker_window_seconds"), 10
                ),
                allowed_http_methods=_string_list(safety.get("allowed_http_methods")),
                read_only_allowlist_paths=_string_list(
                    safety.get("read_only_allowlist_paths")
                ),
                blocked_request_patterns=_string_list(
                    safety.get("blocked_request_patterns")
                ),
                max_evidence_body_bytes=_positive_int(
                    safety.get("max_evidence_body_bytes"), 10 * 1024 * 1024
                ),
            ),
            policy_version=int(time.time()),
        ),
    )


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

    async def sync_engagement_policy(
        self, *, engagement_id: str, runner_id: str
    ) -> None:
        """Push the engagement scope, mode and safety policy to a runner."""
        if self._session_factory is None:
            return
        try:
            engagement_uuid = uuid.UUID(engagement_id)
        except ValueError:
            return
        async with self._session_factory() as session:
            engagement = await session.get(Engagement, engagement_uuid)
            if engagement is None:
                return
            rules = await ensure_engagement_scope_rules(session, engagement)
            await session.commit()
            command = build_sync_policy_command(engagement, list(rules))
        if not await self._hub.send_command(runner_id, command):
            raise RunnerUnavailableError(f"runner {runner_id} went offline")

    async def sync_policy_to_all_runners(self, *, engagement_id: str) -> int:
        pushed = 0
        for runner_id in list(self._hub.online_runners()):
            try:
                await self.sync_engagement_policy(
                    engagement_id=engagement_id, runner_id=runner_id
                )
                pushed += 1
            except Exception:
                continue
        return pushed

    async def _selector_for_engagement(self, engagement_id: str) -> dict[str, str] | None:
        if self._session_factory is None:
            return None
        try:
            engagement_uuid = uuid.UUID(engagement_id)
        except ValueError:
            return None
        async with self._session_factory() as session:
            selector = await session.scalar(
                select(Engagement.runner_selector).where(Engagement.id == engagement_uuid)
            )
        if not isinstance(selector, dict) or not selector:
            return None
        cleaned = {
            str(key).strip(): str(value).strip()
            for key, value in selector.items()
            if str(key).strip() and str(value).strip()
        }
        return cleaned or None

    async def _pick_runner_for_engagement(self, engagement_id: str) -> str:
        selector = await self._selector_for_engagement(engagement_id)
        return await self._pick_runner(selector)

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
        runner_id = await self._pick_runner_for_engagement(engagement_id)
        await self.sync_engagement_policy(engagement_id=engagement_id, runner_id=runner_id)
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
        evidence_key = (
            await self.evidence_object_key(engagement_id=engagement_id, sha256=evidence_sha)
            if evidence_sha
            else None
        )
        return ReplayOutcome(
            status_code=int(event.status_code),
            headers=dict(event.headers),
            body=bytes(event.body).decode("utf-8", "replace"),
            blocked=bool(event.blocked),
            block_reason=str(event.block_reason),
            duration_ms=int(event.duration_ms),
            evidence_sha256=evidence_sha,
            evidence_object_key=evidence_key,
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
        runner_id = await self._pick_runner_for_engagement(engagement_id)
        await self.sync_engagement_policy(engagement_id=engagement_id, runner_id=runner_id)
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
        runner_id = await self._pick_runner_for_engagement(engagement_id)
        await self.sync_engagement_policy(engagement_id=engagement_id, runner_id=runner_id)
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

    async def evidence_object_key(
        self, *, engagement_id: str, sha256: str
    ) -> str | None:
        if not sha256:
            return None
        for upload in reversed(list(self._hub.evidence_uploads.values())):
            if (
                str(upload.get("engagement_id") or "") == engagement_id
                and str(upload.get("sha256") or "") == sha256
            ):
                key = str(upload.get("object_key") or "").strip()
                return key or None
        return None


def body_digest(text: str) -> str:
    """Helper digest used when a replay outcome has no evidence checksum."""
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
