"""Agent role wrappers (Strategist / Operator / Verifier / Compactor / SideQuestion)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from app.domain.enums import LlmInvocationRole, LlmTier
from app.engine.llm_router import ChatMessage, LLMRequest, LLMResponse, ModelRouter
from app.engine.prompt_templates import get_prompt
from app.engine.state import CheckpointStateSnapshot
from app.engine.tools import ToolSpec


class RoleOutputError(RuntimeError):
    """Raised when a role reply cannot be parsed into the expected JSON."""


def parse_json_reply(text: str) -> dict[str, Any]:
    """Extract the first JSON object from an LLM reply (tolerates code fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    decoder = json.JSONDecoder()
    start = cleaned.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(cleaned[start:])
        except json.JSONDecodeError:
            start = cleaned.find("{", start + 1)
            continue
        if isinstance(value, dict):
            return value
        start = cleaned.find("{", start + 1)
    raise RoleOutputError(f"role reply did not contain a JSON object: {text[:200]!r}")


def _tools_json(tools: list[ToolSpec]) -> str:
    return json.dumps([tool.to_prompt_dict() for tool in tools], ensure_ascii=False)


@dataclass(slots=True)
class RoleCallResult:
    payload: dict[str, Any]
    response: LLMResponse


class _BaseRole:
    role_name: str
    invocation_role: str
    tier: str

    def __init__(self, router: ModelRouter) -> None:
        self._router = router

    async def _call(
        self,
        *,
        values: dict[str, Any],
        workspace_id: uuid.UUID | None,
        engagement_id: uuid.UUID | None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> LLMResponse:
        template = get_prompt(self.role_name)
        prompt = template.render(values)
        request = LLMRequest(
            tier=self.tier,
            role=self.invocation_role,
            messages=[ChatMessage(role="system", content=prompt)],
            temperature=temperature,
            max_tokens=max_tokens,
            workspace_id=workspace_id,
            engagement_id=engagement_id,
            metadata={"prompt_role": self.role_name, "prompt_version": template.version},
        )
        return await self._router.complete(request)


class StrategistRole(_BaseRole):
    role_name = "strategist"
    invocation_role = LlmInvocationRole.STRATEGIST.value
    tier = LlmTier.TIER_1_REASONING.value

    async def decide(
        self,
        *,
        snapshot: CheckpointStateSnapshot,
        tools: list[ToolSpec],
        operation_mode: str,
        remaining_steps: int | None,
        experiences_text: str,
        workspace_id: uuid.UUID | None,
        engagement_id: uuid.UUID | None,
        extra_note: str = "",
        skills_text: str = "",
        wave_context: str = "",
        goals: list[dict[str, Any]] | None = None,
        constraints: list[dict[str, Any]] | None = None,
    ) -> RoleCallResult:
        values: dict[str, Any] = {
            "active_goals": json.dumps(snapshot.active_goals, ensure_ascii=False),
            "working_memory_summary": snapshot.working_memory_summary or "none",
            "attempted_actions": json.dumps(
                snapshot.attempted_action_hashes[-20:], ensure_ascii=False
            ),
            "discovered_endpoints": json.dumps(
                snapshot.discovered_endpoint_ids, ensure_ascii=False
            ),
            "operation_mode": operation_mode,
            "remaining_steps": "unlimited" if remaining_steps is None else remaining_steps,
            "instruction": extra_note or "none",
            "experiences": experiences_text or "none",
            "skills": skills_text or "none",
            "tools": _tools_json(tools),
            "wave_context": wave_context or "none",
            "structured_goals": json.dumps(goals or [], ensure_ascii=False),
            "structured_constraints": json.dumps(constraints or [], ensure_ascii=False),
        }
        response = await self._call(
            values=values,
            workspace_id=workspace_id,
            engagement_id=engagement_id,
            max_tokens=4096,
        )
        payload = parse_json_reply(response.content)
        if extra_note:
            payload.setdefault("note", extra_note)
        return RoleCallResult(payload=payload, response=response)

    async def decompose(
        self,
        *,
        engagement_name: str,
        description: str,
        note: str,
        operation_mode: str,
        workspace_id: uuid.UUID | None,
        engagement_id: uuid.UUID | None,
    ) -> RoleCallResult:
        template = get_prompt("planning_intake")
        prompt = template.render(
            {
                "engagement_name": engagement_name,
                "description": description or "none",
                "note": note or "none",
                "operation_mode": operation_mode,
            }
        )
        request = LLMRequest(
            tier=self.tier,
            role=self.invocation_role,
            messages=[ChatMessage(role="system", content=prompt)],
            temperature=0.0,
            max_tokens=4096,
            workspace_id=workspace_id,
            engagement_id=engagement_id,
            metadata={
                "prompt_role": "planning_intake",
                "prompt_version": template.version,
            },
        )
        response = await self._router.complete(request)
        return RoleCallResult(payload=parse_json_reply(response.content), response=response)


class OperatorRole(_BaseRole):
    role_name = "operator"
    invocation_role = LlmInvocationRole.OPERATOR.value
    tier = LlmTier.TIER_2_WORKHORSE.value

    async def choose_tool(
        self,
        *,
        task: str,
        goal: str,
        snapshot: CheckpointStateSnapshot,
        tools: list[ToolSpec],
        operation_mode: str,
        workspace_id: uuid.UUID | None,
        engagement_id: uuid.UUID | None,
        skills_text: str = "",
        rules_text: str = "",
        goals: list[dict[str, Any]] | None = None,
        constraints: list[dict[str, Any]] | None = None,
    ) -> RoleCallResult:
        values: dict[str, Any] = {
            "operation_mode": operation_mode,
            "task_rules": rules_text.strip() or "none",
            "task": task,
            "goal": goal,
            "working_memory_summary": snapshot.working_memory_summary or "none",
            "attempted_actions": json.dumps(
                snapshot.attempted_action_hashes[-20:], ensure_ascii=False
            ),
            "auth_context_keys": ", ".join(sorted(snapshot.auth_context)) or "none",
            "skills": skills_text or "none",
            "tools": _tools_json(tools),
            "structured_goals": json.dumps(goals or [], ensure_ascii=False),
            "structured_constraints": json.dumps(constraints or [], ensure_ascii=False),
        }
        response = await self._call(
            values=values,
            workspace_id=workspace_id,
            engagement_id=engagement_id,
            max_tokens=2048,
        )
        return RoleCallResult(payload=parse_json_reply(response.content), response=response)


class VerifierRole(_BaseRole):
    role_name = "verifier"
    invocation_role = LlmInvocationRole.VERIFIER.value
    tier = LlmTier.TIER_1_REASONING.value

    async def verify(
        self,
        *,
        engagement_id: uuid.UUID | None,
        workspace_id: uuid.UUID | None,
        observations: dict[str, Any],
    ) -> RoleCallResult:
        values: dict[str, Any] = {
            "engagement_id": str(engagement_id or ""),
            "tool": str(observations.get("tool") or ""),
            "target_url": str(observations.get("url") or ""),
            "request_method": str(observations.get("method") or "GET"),
            "request_headers": json.dumps(
                observations.get("headers") or {}, ensure_ascii=False
            ),
            "request_body": str(observations.get("request_body") or ""),
            "status_code": str(observations.get("status_code") or 0),
            "blocked": str(observations.get("blocked", False)),
            "evidence_sha256": str(observations.get("evidence_sha256") or "none"),
            "response_excerpt": str(observations.get("body_excerpt") or "")[:1200],
            "notes": str(observations.get("notes") or "none"),
        }
        response = await self._call(
            values=values,
            workspace_id=workspace_id,
            engagement_id=engagement_id,
            max_tokens=4096,
        )
        return RoleCallResult(payload=parse_json_reply(response.content), response=response)


class CompactorRole(_BaseRole):
    role_name = "compactor"
    invocation_role = LlmInvocationRole.COMPACTOR.value
    tier = LlmTier.TIER_3_FAST.value

    async def compact(
        self,
        *,
        snapshot: CheckpointStateSnapshot,
        context_tokens: int,
        context_window: int,
        usage_ratio: float,
        workspace_id: uuid.UUID | None,
        engagement_id: uuid.UUID | None,
    ) -> RoleCallResult:
        values: dict[str, Any] = {
            "usage_ratio": f"{usage_ratio:.2f}",
            "context_tokens": context_tokens,
            "context_window": context_window,
            "working_memory_summary": snapshot.working_memory_summary or "none",
            "active_goals": json.dumps(snapshot.active_goals, ensure_ascii=False),
            "discovered_endpoints": json.dumps(
                snapshot.discovered_endpoint_ids, ensure_ascii=False
            ),
            "auth_context_keys": ", ".join(sorted(snapshot.auth_context)) or "none",
            "attempted_actions": json.dumps(
                snapshot.attempted_action_hashes[-20:], ensure_ascii=False
            ),
        }
        response = await self._call(
            values=values,
            workspace_id=workspace_id,
            engagement_id=engagement_id,
            max_tokens=2048,
        )
        return RoleCallResult(payload=parse_json_reply(response.content), response=response)


class SideQuestionRole:
    """Read-only side channel; never reuses the main branch transcript."""

    role_name = "side_question"

    def __init__(self, router: ModelRouter) -> None:
        self._router = router

    async def answer(
        self,
        *,
        question: str,
        snapshot: CheckpointStateSnapshot,
        engagement_id: uuid.UUID,
        workspace_id: uuid.UUID,
        checkpoint_node_id: uuid.UUID | None,
        branch_name: str,
    ) -> LLMResponse:
        template = get_prompt(self.role_name)
        prompt = template.render(
            {
                "engagement_id": str(engagement_id),
                "checkpoint_node_id": str(checkpoint_node_id or "none"),
                "branch_name": branch_name,
                "working_memory_summary": snapshot.working_memory_summary or "none",
                "active_goals": json.dumps(snapshot.active_goals, ensure_ascii=False),
                "discovered_endpoints": json.dumps(
                    snapshot.discovered_endpoint_ids, ensure_ascii=False
                ),
                "question": question,
            }
        )
        request = LLMRequest(
            tier=LlmTier.TIER_2_WORKHORSE.value,
            role=LlmInvocationRole.SIDE_QUESTION.value,
            messages=[ChatMessage(role="system", content=prompt)],
            temperature=0.0,
            max_tokens=2048,
            workspace_id=workspace_id,
            engagement_id=engagement_id,
            metadata={"prompt_role": "side_question", "prompt_version": template.version},
        )
        return await self._router.complete(request)
