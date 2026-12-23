"""Controlled-concurrency execution of planner-dispatched exploration branches."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, cast

from sqlalchemy import func, select

from app.domain.enums import (
    CheckpointNodeType,
    EngagementStatus,
    ExplorationBranchStatus,
)
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.domain.services.planning_service import load_pending_plan_revisions
from app.engine.exploration import (
    BRANCH_DUPLICATE_FEEDBACK,
    BranchSpec,
    assign_branch_names,
    create_exploration_branches,
    effective_max_branches,
    mark_branch_status,
    parse_dispatch_specs,
    prepare_branch_specs,
)
from app.engine.orchestrator_extensions import load_engagement_extensions
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary
from app.engine.roles import RoleOutputError
from app.engine.wave_planning import (
    NO_OUTPUT_WAVE_LIMIT,
    build_review_snapshot,
    build_wave_review_context,
    convergence_summary_text,
    list_explored_directions,
    load_main_snapshot,
    summarize_wave,
    trailing_idle_waves,
)


class OrchestratorQueueMixin:
    """Drains the exploration branch queue with an asyncio.Semaphore limit."""

    _session_factory: Any
    _config: OrchestratorConfig
    _emit_status: Any
    _strategist: Any
    _tools: Any
    _add_usage: Any
    _save_checkpoint: Any
    _emit_checkpoint: Any
    _effective_limits: Any
    _run_branch_once: Any
    _planning_context: Any
    _embedder: Any
    _has_other_active_run: Any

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
        """Run one branch, then drain queued exploration branches with concurrency."""
        summary = cast(
            RunSummary,
            await self._run_branch_once(
                engagement_id,
                start_checkpoint_id=start_checkpoint_id,
                branch_name=branch_name,
                instruction_override=instruction_override,
            ),
        )
        if summary.status == "COMPLETED" and summary.terminal_reason is None:
            return await self._advance_after_run(engagement_id, summary, branch_name)
        return summary

    def _effective_max_concurrency(self, engagement: Engagement | None) -> int:
        safety: dict[str, Any] = {}
        if engagement is not None and isinstance(engagement.safety_policy, dict):
            safety = engagement.safety_policy
        raw = safety.get("max_concurrency", self._config.max_concurrency)
        parsed = self._config.max_concurrency
        if isinstance(raw, (int, float, str)) and not isinstance(raw, bool):
            try:
                parsed = int(raw)
            except ValueError:
                parsed = self._config.max_concurrency
        return max(1, min(5, parsed))

    async def _claim_next_exploration_branch(
        self, engagement_id: uuid.UUID
    ) -> tuple[uuid.UUID, str, str] | None:
        """Atomically claim the highest-priority pending exploration branch."""
        async with self._session_factory() as session:
            while True:
                branch = await session.scalar(
                    select(ExplorationBranch)
                    .where(
                        ExplorationBranch.engagement_id == engagement_id,
                        ExplorationBranch.status == ExplorationBranchStatus.PENDING,
                    )
                    .order_by(
                        ExplorationBranch.priority.asc(),
                        ExplorationBranch.created_at.asc(),
                    )
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if branch is None:
                    return None
                if branch.root_checkpoint_id is None:
                    branch.status = ExplorationBranchStatus.FAILED
                    await session.commit()
                    continue
                branch.status = ExplorationBranchStatus.RUNNING
                claimed = (branch.root_checkpoint_id, branch.branch_name, branch.objective)
                await session.commit()
                return claimed

    async def _run_queued_branch(
        self,
        engagement_id: uuid.UUID,
        root_id: uuid.UUID,
        branch_name: str,
        objective: str,
        semaphore: asyncio.Semaphore,
    ) -> RunSummary:
        async with semaphore:
            return cast(
                RunSummary,
                await self._run_branch_once(
                    engagement_id,
                    start_checkpoint_id=root_id,
                    branch_name=branch_name,
                    instruction_override=objective,
                ),
            )

    async def _drain_exploration_branches(
        self, engagement_id: uuid.UUID, initial: RunSummary
    ) -> RunSummary:
        async with self._session_factory() as session:
            engagement = await session.get(Engagement, engagement_id)
            limit = self._effective_max_concurrency(engagement)
        semaphore = asyncio.Semaphore(limit)
        active: set[asyncio.Task[RunSummary]] = set()
        last_summary = initial
        try:
            while True:
                while len(active) < limit:
                    claimed = await self._claim_next_exploration_branch(engagement_id)
                    if claimed is None:
                        break
                    root_id, branch_name, objective = claimed
                    active.add(
                        asyncio.create_task(
                            self._run_queued_branch(
                                engagement_id,
                                root_id,
                                branch_name,
                                objective,
                                semaphore,
                            )
                        )
                    )
                if not active:
                    break
                done, active = await asyncio.wait(
                    active, return_when=asyncio.FIRST_COMPLETED
                )
                fatal = False
                for task in done:
                    result = task.result()
                    if result.status == "BRANCH_PAUSED":
                        continue
                    last_summary = result
                    if result.status != "COMPLETED" or result.terminal_reason is not None:
                        fatal = True
                        break
                if fatal:
                    for other in active:
                        other.cancel()
                    if active:
                        await asyncio.gather(*active, return_exceptions=True)
                    return last_summary
        except asyncio.CancelledError:
            for task in active:
                task.cancel()
            if active:
                await asyncio.gather(*active, return_exceptions=True)
            raise
        return last_summary

    async def _advance_after_run(
        self, engagement_id: uuid.UUID, summary: RunSummary, branch_name: str | None
    ) -> RunSummary:
        if (branch_name or "main") == "main":
            return await self._run_wave_loop(engagement_id, summary)
        drained = await self._drain_exploration_branches(engagement_id, summary)
        if drained.status == "COMPLETED" and drained.terminal_reason is None:
            if not self._has_other_active_run(engagement_id):
                await self._finalize_drained_queue(engagement_id)
        return drained

    async def _latest_wave(self, engagement_id: uuid.UUID) -> int:
        async with self._session_factory() as session:
            value = await session.scalar(
                select(func.max(ExplorationBranch.wave)).where(
                    ExplorationBranch.engagement_id == engagement_id
                )
            )
            return int(value or 0)

    async def run_wave_review(self, engagement_id: uuid.UUID) -> RunSummary:
        """Wake a completed/paused task directly into Planner wave review."""
        async with self._session_factory() as session:
            engagement = await session.get(Engagement, engagement_id)
            if engagement is None:
                return RunSummary(
                    engagement_id=str(engagement_id),
                    branch_name="main",
                    status="FAILED",
                    terminal_reason="ENGAGEMENT_NOT_FOUND",
                )
            if engagement.status in {
                EngagementStatus.CANCELLED,
                EngagementStatus.FAILED,
                EngagementStatus.ARCHIVED,
            }:
                return RunSummary(
                    engagement_id=str(engagement_id),
                    branch_name="main",
                    status="COMPLETED",
                )
            if engagement.status is not EngagementStatus.RUNNING:
                engagement.status = EngagementStatus.RUNNING
                engagement.terminal_reason = None
                await session.commit()
        wave = max(1, await self._latest_wave(engagement_id))
        reviewed = await self._review_wave(engagement_id, wave)
        if reviewed is None:
            return RunSummary(
                engagement_id=str(engagement_id),
                branch_name="main",
                status="COMPLETED",
            )
        converged, summary = reviewed
        if converged:
            return summary
        return await self._run_wave_loop(engagement_id, summary)

    async def _run_wave_loop(
        self, engagement_id: uuid.UUID, initial: RunSummary
    ) -> RunSummary:
        """Drain one wave of Workers, then hand results back to the Planner."""
        summary = initial
        while True:
            if summary.status != "COMPLETED" or summary.terminal_reason is not None:
                return summary
            summary = await self._drain_exploration_branches(engagement_id, summary)
            if summary.status != "COMPLETED" or summary.terminal_reason is not None:
                return summary
            wave = await self._latest_wave(engagement_id)
            if wave <= 0:
                await self._finalize_drained_queue(engagement_id)
                return summary
            reviewed = await self._review_wave(engagement_id, wave)
            if reviewed is None:
                return summary
            converged, summary = reviewed
            if converged:
                return summary

    async def _review_wave(
        self, engagement_id: uuid.UUID, completed_wave: int
    ) -> tuple[bool, RunSummary] | None:
        """Run one Planner wave-review round and dispatch the next wave or converge."""
        async with self._session_factory() as session:
            engagement = await session.get(Engagement, engagement_id)
            if engagement is None or engagement.status in {
                EngagementStatus.CANCELLED,
                EngagementStatus.FAILED,
                EngagementStatus.ARCHIVED,
                EngagementStatus.COMPLETED,
            }:
                return None
            wave_summary = await summarize_wave(session, engagement, completed_wave)
            directions = await list_explored_directions(session, engagement_id)
            revisions = await load_pending_plan_revisions(session, engagement_id)
            previous_idle = await trailing_idle_waves(session, engagement_id)
            if wave_summary.has_output or revisions:
                idle_streak = 0
            else:
                idle_streak = previous_idle + 1
            saturated = idle_streak >= NO_OUTPUT_WAVE_LIMIT and not revisions
            context = build_wave_review_context(
                wave_summary,
                directions,
                idle_streak=idle_streak,
                saturated=saturated,
                revisions=revisions,
            )
            review_snapshot = build_review_snapshot(
                await load_main_snapshot(session, engagement_id), wave_summary, context
            )
            latest_main = await session.scalar(
                select(CheckpointNode)
                .where(
                    CheckpointNode.engagement_id == engagement_id,
                    CheckpointNode.branch_name == "main",
                )
                .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
                .limit(1)
            )
            parent_id = latest_main.id if latest_main is not None else None
            mode = engagement.operation_mode.value
            extensions = await load_engagement_extensions(
                session, engagement, self._tools, embedder=self._embedder
            )
            tools = extensions.registry.list_tools(mode)
            raw_note = ""
            if isinstance(engagement.safety_policy, dict):
                note_value = engagement.safety_policy.get("note")
                if isinstance(note_value, str):
                    raw_note = note_value.strip()[:4000]
            skills_text = extensions.skills_prompt_for(
                " ".join(
                    part
                    for part in [
                        engagement.name,
                        engagement.description or "",
                        raw_note,
                        mode,
                    ]
                    if part
                ),
                operation_mode=mode,
            )
            planning = await self._planning_context(session, engagement_id)
            try:
                strategist = await self._strategist.decide(
                    snapshot=review_snapshot,
                    tools=tools,
                    operation_mode=mode,
                    remaining_steps=None,
                    experiences_text="",
                    workspace_id=engagement.workspace_id,
                    engagement_id=engagement.id,
                    extra_note="",
                    skills_text=skills_text,
                    wave_context=context,
                    goals=planning.goals,
                    constraints=planning.constraints,
                )
            except RoleOutputError as exc:
                return await self._fail_wave_review(
                    session,
                    engagement,
                    completed_wave,
                    idle_streak,
                    "INVALID_AGENT_OUTPUT",
                    str(exc),
                )
            except Exception as exc:  # LLMUnavailableError and engine errors
                failure_reason = (
                    "LLM_UNAVAILABLE"
                    if exc.__class__.__name__ == "LLMUnavailableError"
                    else "ENGINE_ERROR"
                )
                return await self._fail_wave_review(
                    session,
                    engagement,
                    completed_wave,
                    idle_streak,
                    failure_reason,
                    str(exc),
                )
            self._add_usage(review_snapshot, engagement, strategist.response)
            payload = strategist.payload if isinstance(strategist.payload, dict) else {}
            action = str(payload.get("action") or "").strip().lower()
            planner_summary = str(payload.get("summary") or "").strip()
            converged = False
            reason: str | None = None
            branch_specs: list[BranchSpec] = []
            if saturated:
                converged = True
                reason = "NO_OUTPUT_SATURATION"
            elif action == "dispatch":
                dispatch_specs = parse_dispatch_specs(payload.get("branches"))
                if not dispatch_specs:
                    converged = True
                    reason = "EMPTY_DISPATCH"
                else:
                    max_branches = effective_max_branches(
                        engagement, self._config.max_branches
                    )
                    branch_specs, rejection = await prepare_branch_specs(
                        session,
                        engagement=engagement,
                        specs=dispatch_specs,
                        max_branches=max_branches,
                    )
                    if rejection is not None or not branch_specs:
                        converged = True
                        if rejection == BRANCH_DUPLICATE_FEEDBACK:
                            reason = "DUPLICATE_DIRECTIONS"
                        elif rejection is not None and "max_branches" in rejection:
                            reason = "BRANCH_LIMIT"
                        else:
                            reason = (
                                "DUPLICATE_DIRECTIONS"
                                if not branch_specs
                                else "EMPTY_DISPATCH"
                            )
            else:
                converged = True
                reason = "PLANNER_FINALIZE"
            steps_total = sum(int(item.get("steps") or 0) for item in wave_summary.branches)
            if converged:
                reason = reason or "PLANNER_FINALIZE"
                planner_text = (
                    planner_summary
                    if action == "finalize"
                    and reason in {"NO_OUTPUT_SATURATION", "PLANNER_FINALIZE"}
                    else ""
                )
                summary_text = convergence_summary_text(
                    wave_summary, reason, planner_text
                )
                review_snapshot.working_memory_summary = summary_text[:4000]
                plan_payload: dict[str, Any] = {
                    "finalized": True,
                    "summary": summary_text,
                    "decision": payload,
                    "wave": completed_wave + 1,
                    "plan_round": completed_wave + 1,
                    "reviewed_wave": completed_wave,
                    "wave_review": True,
                    "converged": True,
                    "convergence_reason": reason,
                    "wave_stats": wave_summary.stats(),
                    "new_clues": wave_summary.new_clues,
                    "dispatched_branches": [],
                    "dispatched_details": [],
                    "idle_wave_streak": idle_streak,
                    "revisions_applied": len(revisions),
                }
                node_id = await self._save_checkpoint(
                    session,
                    engagement,
                    parent_id,
                    "main",
                    CheckpointNodeType.PLAN,
                    review_snapshot,
                    plan_payload,
                )
                await mark_branch_status(
                    session,
                    engagement_id=engagement.id,
                    branch_name="main",
                    status=ExplorationBranchStatus.COMPLETED,
                    summary=summary_text,
                )
                engagement.status = EngagementStatus.COMPLETED
                engagement.terminal_reason = None
                await session.commit()
                await self._emit_status(engagement, "main")
                return True, RunSummary(
                    engagement_id=str(engagement.id),
                    branch_name="main",
                    status="COMPLETED",
                    terminal_reason=None,
                    steps_executed=steps_total,
                    final_checkpoint_id=str(node_id),
                    final_summary=summary_text,
                )
            assign_branch_names(branch_specs)
            next_round = completed_wave + 1
            branch_titles = [spec.title for spec in branch_specs]
            plan_summary = planner_summary or (
                f"第 {next_round} 轮复盘规划派发 {len(branch_specs)} 个新探索方向"
            )
            plan_payload = {
                "finalized": True,
                "summary": plan_summary,
                "decision": payload,
                "wave": next_round,
                "plan_round": next_round,
                "reviewed_wave": completed_wave,
                "wave_review": True,
                "converged": False,
                "convergence_reason": None,
                "wave_stats": wave_summary.stats(),
                "new_clues": wave_summary.new_clues,
                "dispatched_branches": branch_titles,
                "dispatched_details": [
                    {
                        "title": spec.title,
                        "branch_name": spec.branch_name,
                        "objective": spec.objective,
                        "wave": next_round,
                    }
                    for spec in branch_specs
                ],
                "idle_wave_streak": idle_streak,
                "revisions_applied": len(revisions),
            }
            node_id = await self._save_checkpoint(
                session,
                engagement,
                parent_id,
                "main",
                CheckpointNodeType.PLAN,
                review_snapshot,
                plan_payload,
            )
            created = await create_exploration_branches(
                session,
                engagement=engagement,
                source_snapshot=review_snapshot,
                parent_checkpoint_id=node_id,
                specs=branch_specs,
                wave=next_round,
                rules_text=planning.constraints_text,
            )
            for item in created:
                await self._emit_checkpoint(engagement, item.checkpoint)
            engagement.status = EngagementStatus.RUNNING
            engagement.terminal_reason = None
            await session.commit()
            await self._emit_status(engagement, "main")
            return False, RunSummary(
                engagement_id=str(engagement.id),
                branch_name="main",
                status="COMPLETED",
                terminal_reason=None,
                steps_executed=steps_total,
                final_checkpoint_id=str(node_id),
                final_summary=plan_summary,
            )

    async def _fail_wave_review(
        self,
        session: Any,
        engagement: Engagement,
        completed_wave: int,
        idle_streak: int,
        reason: str,
        detail: str,
    ) -> tuple[bool, RunSummary]:
        del completed_wave, idle_streak
        engagement.status = EngagementStatus.FAILED
        engagement.terminal_reason = reason
        await session.commit()
        await self._emit_status(engagement, "main")
        return True, RunSummary(
            engagement_id=str(engagement.id),
            branch_name="main",
            status="FAILED",
            terminal_reason=reason,
            final_summary=detail[:500],
        )

    async def _finalize_drained_queue(self, engagement_id: uuid.UUID) -> None:
        """Ensure the engagement completes once all queued branches are terminal."""
        async with self._session_factory() as session:
            engagement = await session.get(Engagement, engagement_id)
            if engagement is None or engagement.status in {
                EngagementStatus.COMPLETED,
                EngagementStatus.ARCHIVED,
                EngagementStatus.FAILED,
                EngagementStatus.CANCELLED,
            }:
                return
            unfinished = await session.scalar(
                select(ExplorationBranch.id)
                .where(
                    ExplorationBranch.engagement_id == engagement_id,
                    ExplorationBranch.status.in_(
                        [ExplorationBranchStatus.PENDING, ExplorationBranchStatus.RUNNING]
                    ),
                )
                .limit(1)
            )
            if unfinished is not None:
                return
            engagement.status = EngagementStatus.COMPLETED
            engagement.terminal_reason = None
            await session.commit()
            await self._emit_status(engagement, "main")
