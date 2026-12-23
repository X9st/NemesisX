"""Multi-agent DAG orchestrator (Strategist / Operator / Verifier / Compactor)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import NotFoundError
from app.domain.enums import (
    CheckpointNodeType,
)
from app.domain.models.engagement import Engagement
from app.domain.services.finding_report import build_verifier_observations
from app.engine.exploration import (
    BRANCH_STALLED_REASON,
    BranchSpec,
    has_websocket_tool,
    parse_dispatch_specs,
)
from app.engine.http_evidence import normalize_request_key
from app.engine.llm_router import ModelRouter
from app.engine.memory import Embedder, HashEmbedder
from app.engine.orchestrator_extensions import load_engagement_extensions
from app.engine.orchestrator_guards import (
    DUPLICATE_REQUEST_MESSAGE,
    OrchestratorGuardsMixin,
    build_effective_instruction,
)
from app.engine.orchestrator_lifecycle import OrchestratorLifecycleMixin
from app.engine.orchestrator_queue import OrchestratorQueueMixin
from app.engine.orchestrator_tools import OrchestratorToolsMixin
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary
from app.engine.request_dedupe import update_fingerprint_hint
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


class Orchestrator(
    OrchestratorGuardsMixin,
    OrchestratorQueueMixin,
    OrchestratorLifecycleMixin,
    OrchestratorToolsMixin,
):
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
        other_active_run_checker: Callable[[uuid.UUID], bool] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._router = router
        self._tools = tools
        self._gateway = gateway
        self._embedder: Embedder = embedder or HashEmbedder()
        self._config = config or OrchestratorConfig()
        self._events = events
        self._other_active_run_checker = other_active_run_checker
        self._strategist = StrategistRole(router)
        self._operator = OperatorRole(router)
        self._verifier = VerifierRole(router)
        self._compactor = CompactorRole(router)

    # -- public entrypoints ----------------------------------------------
    async def _run_branch_once(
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

            extensions = await load_engagement_extensions(
                session, engagement, self._tools, embedder=self._embedder
            )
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
            snapshot, parent_id = await self._run_intake(
                session, engagement, snapshot, parent_id, resolved_branch
            )
            raw_note = ""
            if isinstance(engagement.safety_policy, dict):
                note_value = engagement.safety_policy.get("note")
                if isinstance(note_value, str):
                    raw_note = note_value.strip()[:4000]
            human_instruction = (
                instruction_override or await self._fork_instruction(
                    session, engagement_id, start_checkpoint_id
                )
            ).strip()
            effective_instruction = build_effective_instruction(
                raw_note=raw_note,
                human_instruction=human_instruction,
                branch_name=resolved_branch,
            )
            summary = RunSummary(
                engagement_id=str(engagement.id),
                branch_name=resolved_branch,
                status="RUNNING",
            )
            max_steps, max_tokens, context_window = self._effective_limits(engagement)
            mode = engagement.operation_mode.value
            websocket_tool_available = has_websocket_tool(tool_registry.all_tools())
            last_hash: str | None = None
            repeat_streak = 0
            failure_streak = 0
            context_tokens = 0
            run_steps = 0
            finalize_guard_used = False
            child_dispatch_rejections = 0
            try:
                while True:
                    if max_steps is not None and run_steps >= max_steps:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_STEP_REASON,
                            steps_this_run=run_steps,
                        )
                    if max_tokens is not None and snapshot.branch_token_usage >= max_tokens:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_TOKEN_REASON,
                            steps_this_run=run_steps,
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
                        if max_tokens is not None and snapshot.branch_token_usage >= max_tokens:
                            return await self._wrapup(
                                session,
                                engagement,
                                snapshot,
                                parent_id,
                                resolved_branch,
                                summary,
                                reason=_TERMINAL_TOKEN_REASON,
                                steps_this_run=run_steps,
                            )

                    experiences_text = await self._retrieve_experiences(
                        session, engagement, snapshot
                    )
                    strategist_skills = extensions.skills_prompt_for(
                        " ".join(
                            part
                            for part in [
                                engagement.name,
                                engagement.description or "",
                                effective_instruction or "",
                                *snapshot.active_goals,
                                snapshot.working_memory_summary,
                                mode,
                            ]
                            if part
                        ),
                        operation_mode=mode,
                    )
                    tools = tool_registry.list_tools(mode)
                    planning = await self._planning_context(session, engagement.id)
                    prompt_instruction = build_effective_instruction(
                        raw_note="" if planning.structured else raw_note,
                        human_instruction=human_instruction,
                        branch_name=resolved_branch,
                    )
                    strategist = await self._strategist.decide(
                        snapshot=snapshot,
                        tools=tools,
                        operation_mode=mode,
                        remaining_steps=(
                            None if max_steps is None else max(0, max_steps - run_steps)
                        ),
                        experiences_text=experiences_text,
                        workspace_id=engagement.workspace_id,
                        engagement_id=engagement.id,
                        extra_note=prompt_instruction,
                        skills_text=strategist_skills,
                        goals=planning.goals,
                        constraints=planning.constraints,
                    )
                    self._add_usage(snapshot, engagement, strategist.response)
                    context_tokens += strategist.response.usage.total_tokens
                    if max_tokens is not None and snapshot.branch_token_usage >= max_tokens:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_TOKEN_REASON,
                            steps_this_run=run_steps,
                        )
                    action = str(strategist.payload.get("action") or "").strip().lower()
                    if action == "dispatch" and resolved_branch != "main":
                        child_dispatch_rejections += 1
                        paused_summary, parent_id = await self._reject_child_dispatch(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            strategist_payload=strategist.payload,
                            run_steps=run_steps,
                            rejection_count=child_dispatch_rejections,
                        )
                        if paused_summary is not None:
                            return paused_summary
                        continue
                    dispatch_specs: list[BranchSpec] = []
                    if action == "dispatch":
                        dispatch_specs = parse_dispatch_specs(
                            strategist.payload.get("branches")
                        )
                        if not dispatch_specs:
                            action = "finalize"
                    if action in {"finalize", "dispatch"}:
                        finished = await self._finish_branch(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            strategist_payload=strategist.payload,
                            action=action,
                            dispatch_specs=dispatch_specs,
                            run_steps=run_steps,
                            max_steps=max_steps,
                            guard_used=finalize_guard_used,
                            websocket_tool_available=websocket_tool_available,
                        )
                        if finished is None:
                            finalize_guard_used = True
                            continue
                        return finished

                    task = str(
                        strategist.payload.get("task")
                        or strategist.payload.get("goal")
                        or "explore the target"
                    )
                    goal = str(
                        strategist.payload.get("goal")
                        or (snapshot.active_goals[0] if snapshot.active_goals else "objective")
                    )
                    operator_skills = extensions.skills_prompt_for(
                        " ".join(
                            part
                            for part in [task, goal, snapshot.working_memory_summary, mode]
                            if part
                        ),
                        operation_mode=mode,
                    )
                    operator = await self._operator.choose_tool(
                        task=task,
                        goal=goal,
                        snapshot=snapshot,
                        tools=tools,
                        operation_mode=mode,
                        workspace_id=engagement.workspace_id,
                        engagement_id=engagement.id,
                        skills_text=operator_skills,
                        rules_text=planning.constraints_summary,
                        goals=planning.goals,
                        constraints=planning.constraints,
                    )
                    self._add_usage(snapshot, engagement, operator.response)
                    context_tokens += operator.response.usage.total_tokens
                    if max_tokens is not None and snapshot.branch_token_usage >= max_tokens:
                        return await self._wrapup(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason=_TERMINAL_TOKEN_REASON,
                            steps_this_run=run_steps,
                        )
                    tool_name = str(operator.payload.get("tool") or "").strip()
                    raw_arguments = operator.payload.get("arguments")
                    arguments: dict[str, Any] = (
                        raw_arguments if isinstance(raw_arguments, dict) else {}
                    )
                    step_hash = action_hash(tool_name, arguments)
                    spec = tool_registry.get(tool_name)
                    request_key: str | None = None
                    if spec is not None and spec.executor == "runner_replay_http":
                        headers_raw = arguments.get("headers")
                        body_value = arguments.get("body")
                        if body_value is None:
                            body_text: str | None = None
                        elif isinstance(body_value, str):
                            body_text = body_value
                        else:
                            body_text = json.dumps(body_value, ensure_ascii=False)
                        request_key = normalize_request_key(
                            str(arguments.get("method") or "GET"),
                            str(arguments.get("url") or ""),
                            headers=headers_raw if isinstance(headers_raw, dict) else None,
                            body=body_text,
                        )
                    tool_error = False
                    tool_started = time.monotonic()
                    fingerprint_claim = None
                    duplicate_error = DUPLICATE_REQUEST_MESSAGE
                    duplicate_detected = False
                    if (
                        spec is not None
                        and spec.executor == "runner_replay_http"
                        and request_key
                    ):
                        duplicate_detected, duplicate_error, fingerprint_claim = (
                            await self._claim_replay_request(
                                session,
                                engagement,
                                snapshot,
                                request_key=request_key,
                                branch_name=resolved_branch,
                                method=str(arguments.get("method") or "GET").upper(),
                                url=str(arguments.get("url") or ""),
                                step_hash=step_hash,
                            )
                        )
                    if spec is None or not tool_registry.is_visible(tool_name, mode):
                        result: dict[str, Any] = {
                            "error": f"tool {tool_name!r} is unavailable in {mode} mode",
                            "status_code": 0,
                            "blocked": False,
                        }
                        tool_error = True
                    elif duplicate_detected:
                        result = {
                            "error": duplicate_error,
                            "status_code": 0,
                            "blocked": False,
                            "duplicate": True,
                            "url": str(arguments.get("url") or ""),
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
                    clues_before = len(snapshot.discovered_clues)
                    self._record_observation(snapshot, tool_name, arguments, result)
                    auto_expanded = await self._auto_expand_scope(
                        session, engagement, snapshot, result
                    )
                    new_clues = snapshot.discovered_clues[clues_before:]
                    snapshot.step_count += 1
                    run_steps += 1
                    if step_hash not in snapshot.attempted_action_hashes:
                        snapshot.attempted_action_hashes.append(step_hash)
                    if (
                        request_key is not None
                        and request_key not in snapshot.attempted_request_keys
                    ):
                        snapshot.attempted_request_keys.append(request_key)
                        snapshot.attempted_request_keys = snapshot.attempted_request_keys[-400:]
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
                    if fingerprint_claim is not None and fingerprint_claim.record_id is not None:
                        hint = "; ".join(
                            f"{clue.get('kind')}:{clue.get('value')}"
                            for clue in new_clues[:6]
                        )
                        if not hint:
                            hint = " ".join(str(result.get("body") or "").split())[:180]
                        await update_fingerprint_hint(
                            session,
                            fingerprint_claim.record_id,
                            checkpoint_node_id=tool_checkpoint_id,
                            hint=hint or None,
                        )

                    if not tool_error and spec is not None and self._should_verify(spec, result):
                        verification = await self._verifier.verify(
                            engagement_id=engagement.id,
                            workspace_id=engagement.workspace_id,
                            observations=build_verifier_observations(
                                tool_name, arguments, result
                            ),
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

                    if (
                        (tool_error or bool(result.get("blocked")))
                        and not state_delta
                        and not new_clues
                    ):
                        failure_streak += 1
                    else:
                        failure_streak = 0
                    repeat_key = request_key or step_hash
                    if last_hash is None or repeat_key != last_hash:
                        repeat_streak = 0 if state_delta else 1
                    else:
                        repeat_streak = 0 if state_delta else repeat_streak + 1
                    last_hash = repeat_key

                    if (
                        repeat_streak >= self._config.repeated_action_limit
                        or failure_streak >= self._config.repeated_action_limit
                    ):
                        return await self._pause_branch_stalled(
                            session,
                            engagement,
                            snapshot,
                            parent_id,
                            resolved_branch,
                            summary,
                            reason="STALLED" if resolved_branch == "main" else "BRANCH_STALLED",
                            detail=BRANCH_STALLED_REASON,
                            run_steps=run_steps,
                            tool_name=tool_name,
                            repeat_count=max(repeat_streak, failure_streak),
                        )

                    await session.commit()
                    if auto_expanded:
                        await self._sync_policy_to_all_runners(engagement.id)
            except asyncio.CancelledError:
                await asyncio.shield(self._finalize_cancel(engagement_id, resolved_branch, summary))
                return summary
            except RoleOutputError as exc:
                return await self._fail_engagement(
                    session,
                    engagement,
                    summary,
                    "INVALID_AGENT_OUTPUT",
                    str(exc),
                    branch_name=resolved_branch,
                )
            except Exception as exc:  # LLMUnavailableError and other engine errors
                reason = (
                    "LLM_UNAVAILABLE"
                    if exc.__class__.__name__ == "LLMUnavailableError"
                    else "ENGINE_ERROR"
                )
                return await self._fail_engagement(
                    session,
                    engagement,
                    summary,
                    reason,
                    str(exc),
                    branch_name=resolved_branch,
                )

    # -- branch preparation ----------------------------------------------
