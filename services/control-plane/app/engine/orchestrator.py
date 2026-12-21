"""Multi-agent DAG orchestrator (Strategist / Operator / Verifier / Compactor)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import NotFoundError
from app.domain.enums import CheckpointNodeType, EngagementStatus
from app.domain.models.engagement import Engagement
from app.engine.llm_router import ModelRouter
from app.engine.memory import Embedder, HashEmbedder
from app.engine.orchestrator_extensions import load_engagement_extensions
from app.engine.orchestrator_lifecycle import OrchestratorLifecycleMixin
from app.engine.orchestrator_tools import OrchestratorToolsMixin
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary
from app.engine.roles import (
    CompactorRole,
    OperatorRole,
    RoleOutputError,
    StrategistRole,
    VerifierRole,
)
from app.engine.runner_bridge import RunnerCommandTimeout, RunnerGateway
from app.engine.state import action_hash
from app.engine.tools import ToolRegistry
from app.events import EventBus

_TERMINAL_TOKEN_REASON = "TOKEN_BUDGET_EXCEEDED"
_TERMINAL_STEP_REASON = "MAX_STEPS_EXCEEDED"

__all__ = ["Orchestrator", "OrchestratorConfig", "RunSummary"]


class Orchestrator(OrchestratorLifecycleMixin, OrchestratorToolsMixin):
    """Process-internal async DAG state machine driving the four agent roles."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        router: ModelRouter,
        tools: ToolRegistry,
        gateway: RunnerGateway,
        embedder: Embedder | None = None,
        config: OrchestratorConfig | None = None,
        events: EventBus | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._router = router
        self._tools = tools
        self._gateway = gateway
        self._embedder: Embedder = embedder or HashEmbedder()
        self._config = config or OrchestratorConfig()
        self._events = events
        self._strategist = StrategistRole(router)
        self._operator = OperatorRole(router)
        self._verifier = VerifierRole(router)
        self._compactor = CompactorRole(router)

    # -- public entrypoints ----------------------------------------------
    async def run_engagement(self, engagement_id: uuid.UUID) -> RunSummary:
        return await self.run_branch(engagement_id, branch_name="main")

    async def run_branch(
        self,
        engagement_id: uuid.UUID,
        *,
        start_checkpoint_id: uuid.UUID | None = None,
        branch_name: str | None = None,
        instruction_override: str | None = None,
    ) -> RunSummary:
        async with self._session_factory() as session:
            engagement = await session.scalar(
                select(Engagement).where(
                    Engagement.id == engagement_id, Engagement.deleted_at.is_(None)
                )
            )
            if engagement is None:
                raise NotFoundError("Engagement not found")

            extensions = await load_engagement_extensions(session, engagement, self._tools)
            tool_registry = extensions.registry
            extensions_meta = {
                "skills": extensions.skills_meta,
                "mcp_servers": extensions.mcp_servers_meta,
                "custom_tools": extensions.custom_tools_meta,
            }
            snapshot, parent_id, resolved_branch = await self._prepare_branch(
                session,
                engagement,
                start_checkpoint_id=start_checkpoint_id,
                branch_name=branch_name,
                extensions_payload=extensions_meta,
            )
            effective_instruction = instruction_override or await self._fork_instruction(
                session, engagement_id, start_checkpoint_id
            )
            summary = RunSummary(
                engagement_id=str(engagement.id),
                branch_name=resolved_branch,
                status="RUNNING",
            )
            max_steps, max_tokens, context_window = self._effective_limits(engagement)
            mode = engagement.operation_mode.value
            last_hash: str | None = None
            repeat_streak = 0
            context_tokens = 0
            try:
                while True:
                    if snapshot.step_count >= max_steps:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_STEP_REASON,
                        )
                    if snapshot.branch_token_usage >= max_tokens:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_TOKEN_REASON,
                        )

                    threshold = int(context_window * self._config.compact_threshold)
                    if threshold > 0 and context_tokens >= threshold:
                        compaction = await self._compactor.compact(
                            snapshot=snapshot,
                            context_tokens=context_tokens,
                            context_window=context_window,
                            usage_ratio=context_tokens / context_window,
                            workspace_id=engagement.workspace_id,
                            engagement_id=engagement.id,
                        )
                        self._add_usage(snapshot, engagement, compaction.response)
                        context_tokens += compaction.response.usage.total_tokens
                        new_summary = str(
                            compaction.payload.get("working_memory_summary") or ""
                        ).strip()
                        if new_summary:
                            snapshot.working_memory_summary = new_summary[:4000]
                        parent_id = await self._save_checkpoint(
                            session,
                            engagement,
                            parent_id,
                            resolved_branch,
                            CheckpointNodeType.COMPACTION,
                            snapshot,
                            {
                                "usage_ratio": round(
                                    threshold / context_window if context_window else 0, 4
                                ),
                                "pinned_facts": compaction.payload.get("pinned_facts"),
                                "dropped": compaction.payload.get("dropped"),
                            },
                        )
                        context_tokens = 0
                        if snapshot.branch_token_usage >= max_tokens:
                            return await self._wrapup(
                                session,
                                engagement,
                                snapshot,
                                parent_id,
                                resolved_branch,
                                summary,
                                reason=_TERMINAL_TOKEN_REASON,
                            )

                    experiences_text = await self._retrieve_experiences(
                        session, engagement, snapshot
                    )
                    tools = tool_registry.list_tools(mode)
                    strategist = await self._strategist.decide(
                        snapshot=snapshot,
                        tools=tools,
                        operation_mode=mode,
                        remaining_steps=max(0, max_steps - snapshot.step_count),
                        experiences_text=experiences_text,
                        workspace_id=engagement.workspace_id,
                        engagement_id=engagement.id,
                        extra_note=effective_instruction,
                        skills_text=extensions.skills_text,
                    )
                    self._add_usage(snapshot, engagement, strategist.response)
                    context_tokens += strategist.response.usage.total_tokens
                    if snapshot.branch_token_usage >= max_tokens:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_TOKEN_REASON,
                        )
                    action = str(strategist.payload.get("action") or "").strip().lower()
                    if action == "finalize":
                        final_summary = str(
                            strategist.payload.get("summary") or "engagement finalized"
                        )
                        if final_summary:
                            snapshot.working_memory_summary = final_summary[:4000]
                        parent_id = await self._save_checkpoint(
                            session,
                            engagement,
                            parent_id,
                            resolved_branch,
                            CheckpointNodeType.PLAN,
                            snapshot,
                            {
                                "finalized": True,
                                "summary": final_summary,
                                "decision": strategist.payload,
                            },
                        )
                        engagement.status = EngagementStatus.COMPLETED
                        engagement.terminal_reason = None
                        await session.commit()
                        await self._emit_status(engagement, resolved_branch)
                        summary.status = "COMPLETED"
                        summary.final_summary = final_summary
                        summary.steps_executed = snapshot.step_count
                        summary.final_checkpoint_id = str(parent_id)
                        return summary

                    task = str(
                        strategist.payload.get("task")
                        or strategist.payload.get("goal")
                        or "explore the target"
                    )
                    goal = str(
                        strategist.payload.get("goal")
                        or (snapshot.active_goals[0] if snapshot.active_goals else "objective")
                    )
                    operator = await self._operator.choose_tool(
                        task=task,
                        goal=goal,
                        snapshot=snapshot,
                        tools=tools,
                        operation_mode=mode,
                        workspace_id=engagement.workspace_id,
                        engagement_id=engagement.id,
                        skills_text=extensions.skills_text,
                    )
                    self._add_usage(snapshot, engagement, operator.response)
                    context_tokens += operator.response.usage.total_tokens
                    if snapshot.branch_token_usage >= max_tokens:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_TOKEN_REASON,
                        )
                    tool_name = str(operator.payload.get("tool") or "").strip()
                    raw_arguments = operator.payload.get("arguments")
                    arguments: dict[str, Any] = (
                        raw_arguments if isinstance(raw_arguments, dict) else {}
                    )
                    step_hash = action_hash(tool_name, arguments)
                    spec = tool_registry.get(tool_name)
                    tool_error = False
                    tool_started = time.monotonic()
                    if spec is None or not tool_registry.is_visible(tool_name, mode):
                        result: dict[str, Any] = {
                            "error": f"tool {tool_name!r} is unavailable in {mode} mode",
                            "status_code": 0,
                            "blocked": False,
                        }
                        tool_error = True
                    else:
                        try:
                            result = await self._execute_tool(
                                engagement, parent_id, spec, arguments
                            )
                        except RunnerCommandTimeout as exc:
                            result = {"error": str(exc), "status_code": 0, "blocked": False}
                            tool_error = True
                        except Exception as exc:  # tool/runtime errors are observations
                            result = {"error": str(exc), "status_code": 0, "blocked": False}
                            tool_error = True

                    duration_ms = max(0, int((time.monotonic() - tool_started) * 1000))
                    snapshot.step_count += 1
                    if step_hash not in snapshot.attempted_action_hashes:
                        snapshot.attempted_action_hashes.append(step_hash)
                    state_delta = False
                    asset_id: uuid.UUID | None = None
                    if (
                        not tool_error
                        and spec is not None
                        and spec.executor == "runner_replay_http"
                        and result.get("url")
                        and not result.get("blocked")
                        and int(result.get("status_code") or 0) > 0
                    ):
                        asset_id, asset_created = await self._record_endpoint(
                            session, engagement, snapshot, result
                        )
                        state_delta = state_delta or asset_created

                    checkpoint_payload: dict[str, Any] = {
                        "tool": tool_name,
                        "arguments": arguments,
                        "action_hash": step_hash,
                        "duration_ms": duration_ms,
                        "result": self._summarize_result(result),
                        **extensions_meta,
                    }
                    parent_id = await self._save_checkpoint(
                        session,
                        engagement,
                        parent_id,
                        resolved_branch,
                        CheckpointNodeType.TOOL_CALL,
                        snapshot,
                        checkpoint_payload,
                    )
                    tool_checkpoint_id = parent_id

                    if not tool_error and spec is not None and self._should_verify(spec, result):
                        verification = await self._verifier.verify(
                            engagement_id=engagement.id,
                            workspace_id=engagement.workspace_id,
                            observations={
                                "tool": tool_name,
                                "url": result.get("url", ""),
                                "status_code": result.get("status_code", 0),
                                "blocked": result.get("blocked", False),
                                "evidence_sha256": result.get("evidence_sha256"),
                                "body_excerpt": result.get("body", ""),
                                "notes": json.dumps(arguments, ensure_ascii=False)[:400],
                            },
                        )
                        self._add_usage(snapshot, engagement, verification.response)
                        context_tokens += verification.response.usage.total_tokens
                        confirmed, finding_node_id = await self._apply_verification(
                            session,
                            engagement,
                            snapshot,
                            tool_checkpoint_id,
                            resolved_branch,
                            result,
                            arguments,
                            verification.payload,
                            asset_id,
                            effective_instruction,
                        )
                        if confirmed:
                            state_delta = True
                            summary.findings_confirmed += 1
                            if finding_node_id is not None:
                                parent_id = finding_node_id

                    if last_hash is None or step_hash != last_hash:
                        repeat_streak = 0 if state_delta else 1
                    else:
                        repeat_streak = 0 if state_delta else repeat_streak + 1
                    last_hash = step_hash

                    if repeat_streak >= self._config.repeated_action_limit:
                        parent_id = await self._save_checkpoint(
                            session,
                            engagement,
                            parent_id,
                            resolved_branch,
                            CheckpointNodeType.PLAN,
                            snapshot,
                            {
                                "stalled": True,
                                "action_hash": step_hash,
                                "repeat_count": repeat_streak,
                                "tool": tool_name,
                            },
                        )
                        engagement.status = EngagementStatus.PAUSED
                        engagement.terminal_reason = "STALLED"
                        await session.commit()
                        await self._emit_status(engagement, resolved_branch)
                        summary.status = "STALLED"
                        summary.terminal_reason = "STALLED"
                        summary.steps_executed = snapshot.step_count
                        summary.final_checkpoint_id = str(parent_id)
                        return summary

                    await session.commit()
            except asyncio.CancelledError:
                await asyncio.shield(self._finalize_cancel(engagement_id, resolved_branch, summary))
                return summary
            except RoleOutputError as exc:
                return await self._fail_engagement(
                    session, engagement, summary, "INVALID_AGENT_OUTPUT", str(exc)
                )
            except Exception as exc:  # LLMUnavailableError and other engine errors
                reason = (
                    "LLM_UNAVAILABLE"
                    if exc.__class__.__name__ == "LLMUnavailableError"
                    else "ENGINE_ERROR"
                )
                return await self._fail_engagement(session, engagement, summary, reason, str(exc))

    # -- branch preparation ----------------------------------------------
