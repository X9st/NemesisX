"""Shared test doubles for Milestone 3 engine tests."""

from __future__ import annotations

import inspect
import json
from collections import deque
from collections.abc import Callable
from typing import Any

from app.core.config import Settings
from app.engine.llm_router import LLMRequest, LLMResponse, LLMUsage
from app.engine.runner_bridge import PlaybookOutcome, ReplayOutcome, ToolOutcome
from app.engine.runtime import EngineRuntime, build_engine_runtime
from app.infra.runner_hub import RunnerSessionHub


class ScriptedRouter:
    """Deterministic stand-in for ModelRouter driven by per-role scripts."""

    def __init__(
        self,
        scripts: dict[str, list[Any]] | None = None,
        *,
        usage_tokens: int = 10,
    ) -> None:
        self.scripts: dict[str, deque[Any]] = {
            role: deque(items) for role, items in (scripts or {}).items()
        }
        self.defaults: dict[str, Any] = {}
        self.requests: list[LLMRequest] = []
        self.intake_requests: list[LLMRequest] = []
        self.usage_tokens = usage_tokens

    def push(self, role: str, *responses: Any) -> None:
        self.scripts.setdefault(role, deque()).extend(responses)

    def set_default(self, role: str, response: Any) -> None:
        self.defaults[role] = response

    def _next_for(self, role: str) -> str:
        queue = self.scripts.get(role)
        if queue:
            item = queue.popleft()
        elif role in self.defaults:
            item = self.defaults[role]
        else:
            raise AssertionError(f"ScriptedRouter has no response for role {role!r}")
        if isinstance(item, str):
            return item
        return json.dumps(item, ensure_ascii=False)

    async def complete(self, request: LLMRequest) -> LLMResponse:
        metadata = request.metadata if isinstance(request.metadata, dict) else {}
        if metadata.get("prompt_role") == "planning_intake":
            self.intake_requests.append(request)
            queue = self.scripts.get("PLANNING_INTAKE")
            if queue:
                item = queue.popleft()
            elif "PLANNING_INTAKE" in self.defaults:
                item = self.defaults["PLANNING_INTAKE"]
            else:
                item = {"goals": [], "constraints": []}
            content = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        else:
            self.requests.append(request)
            content = self._next_for(request.role)
        return LLMResponse(
            content=content,
            endpoint_id="scripted",
            provider="MOCK",
            model="scripted",
            usage=LLMUsage(
                prompt_tokens=self.usage_tokens,
                completion_tokens=self.usage_tokens,
            ),
            latency_ms=1,
            invocation_log_ids=[],
        )

    async def aclose(self) -> None:
        return None

    def health_snapshot(self) -> dict[str, Any]:
        return {}

    def requests_for(self, role: str) -> list[LLMRequest]:
        return [request for request in self.requests if request.role == role]


class FakeGateway:
    """In-memory RunnerGateway that records calls and returns canned outcomes."""

    def __init__(self) -> None:
        self.replay_calls: list[dict[str, Any]] = []
        self.playbook_calls: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.cancel_engagement_calls: list[tuple[str, str]] = []
        self.cancel_task_calls: list[tuple[str, str, str]] = []
        self.sync_policy_calls: list[str] = []
        self.playbook_verdict = "STILL_VULNERABLE"
        self.replay_default_body = '{"data":{"owner_phone":"13800000000"}}'
        self.evidence_object_keys: dict[tuple[str, str], str] = {}
        self.replay_responder: Callable[..., Any] | None = None
        self.playbook_responder: Callable[..., Any] | None = None

    async def _maybe(self, value: Any) -> Any:
        if inspect.isawaitable(value):
            return await value
        return value

    async def select_runner(
        self, *, engagement_id: str, runner_selector: dict[str, str] | None = None
    ) -> str | None:
        return "runner-fake"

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
        call = {
            "engagement_id": engagement_id,
            "checkpoint_node_id": checkpoint_node_id,
            "method": method,
            "url": url,
            "headers": headers,
            "body": body,
            "timeout_seconds": timeout_seconds,
        }
        self.replay_calls.append(call)
        if self.replay_responder is not None:
            return await self._maybe(self.replay_responder(**call))
        return ReplayOutcome(
            status_code=200,
            headers={"Content-Type": "application/json"},
            body=self.replay_default_body,
            url=url,
            method=method.upper(),
            evidence_sha256="e" * 64,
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
        call = {
            "engagement_id": engagement_id,
            "checkpoint_node_id": checkpoint_node_id,
            "playbook_yaml": playbook_yaml,
            "variables": variables,
            "timeout_seconds": timeout_seconds,
        }
        self.playbook_calls.append(call)
        if self.playbook_responder is not None:
            return await self._maybe(self.playbook_responder(**call))
        return PlaybookOutcome(
            verdict=self.playbook_verdict, reason="fake self-check", task_id="task-pb"
        )

    async def execute_tool(
        self,
        *,
        engagement_id: str,
        checkpoint_node_id: str | None,
        tool_name: str,
        arguments_json: str = "",
        timeout_seconds: float = 120.0,
    ) -> ToolOutcome:
        self.tool_calls.append(
            {
                "engagement_id": engagement_id,
                "checkpoint_node_id": checkpoint_node_id,
                "tool_name": tool_name,
                "arguments_json": arguments_json,
                "timeout_seconds": timeout_seconds,
            }
        )
        return ToolOutcome(
            status="TASK_STATUS_SUCCEEDED",
            exit_code=0,
            result_json='{"ok":true}',
        )

    async def cancel_task(self, runner_id: str, task_id: str, reason: str = "cancelled") -> None:
        self.cancel_task_calls.append((runner_id, task_id, reason))

    async def cancel_engagement(self, engagement_id: str, reason: str = "cancelled") -> int:
        self.cancel_engagement_calls.append((engagement_id, reason))
        return 1

    async def evidence_object_key(
        self, *, engagement_id: str, sha256: str
    ) -> str | None:
        return self.evidence_object_keys.get((str(engagement_id), sha256))

    async def sync_policy_to_all_runners(self, *, engagement_id: str) -> int:
        self.sync_policy_calls.append(engagement_id)
        return 1


def make_test_engine(
    router: Any | None = None,
    gateway: Any | None = None,
    *,
    hub: RunnerSessionHub | None = None,
) -> EngineRuntime:
    """Build an EngineRuntime wired to test doubles."""
    from app.engine.orchestrator import OrchestratorConfig

    return build_engine_runtime(
        Settings(),
        router=router or ScriptedRouter(),
        gateway=gateway or FakeGateway(),
        hub=hub or RunnerSessionHub(),
        config=OrchestratorConfig(),
    )
