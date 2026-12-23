"""Controlled-concurrency execution of planner-dispatched exploration branches."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, cast

from sqlalchemy import func, select

from app.domain.enums import (
    EngagementStatus,
    ExplorationBranchStatus,
)
from app.domain.models.engagement import Engagement
from app.domain.models.exploration import ExplorationBranch
from app.engine.exploration import cancel_pending_branches
from app.engine.global_budget import BUDGET_REASONS
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary
from app.engine.orchestrator_wave_review import review_wave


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
    _budget_reason: Any
    _finalize_global_budget: Any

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

    async def _cancel_pending_for_budget(self, engagement_id: uuid.UUID) -> None:
        async with self._session_factory() as session:
            await cancel_pending_branches(
                session,
                engagement_id,
                reason="全局预算上限已触达，待执行分支已停止",
            )
            await session.commit()

    async def _drain_exploration_branches(
        self, engagement_id: uuid.UUID, initial: RunSummary
    ) -> RunSummary:
        async with self._session_factory() as session:
            engagement = await session.get(Engagement, engagement_id)
            limit = self._effective_max_concurrency(engagement)
            max_steps, max_tokens, _ = self._effective_limits(engagement)
        semaphore = asyncio.Semaphore(limit)
        active: set[asyncio.Task[RunSummary]] = set()
        last_summary = initial
        budget_reason: str | None = None
        try:
            while True:
                while len(active) < limit and budget_reason is None:
                    budget_reason = await self._budget_reason(
                        engagement_id, max_steps=max_steps, max_tokens=max_tokens
                    )
                    if budget_reason is not None:
                        await self._cancel_pending_for_budget(engagement_id)
                        break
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
                    if result.terminal_reason in BUDGET_REASONS:
                        budget_reason = result.terminal_reason
                        await self._cancel_pending_for_budget(engagement_id)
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
        if budget_reason is not None:
            return RunSummary(
                engagement_id=str(engagement_id),
                branch_name="main",
                status="COMPLETED",
                terminal_reason=budget_reason,
                steps_executed=last_summary.steps_executed,
                final_checkpoint_id=last_summary.final_checkpoint_id,
                final_summary=f"Global budget limit reached ({budget_reason})",
            )
        return last_summary

    async def _advance_after_run(
        self, engagement_id: uuid.UUID, summary: RunSummary, branch_name: str | None
    ) -> RunSummary:
        if (branch_name or "main") == "main":
            return await self._run_wave_loop(engagement_id, summary)
        drained = await self._drain_exploration_branches(engagement_id, summary)
        if drained.terminal_reason in BUDGET_REASONS:
            return cast(
                RunSummary,
                await self._finalize_global_budget(engagement_id, drained.terminal_reason),
            )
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
            if summary.terminal_reason in BUDGET_REASONS:
                return cast(
                    RunSummary,
                    await self._finalize_global_budget(
                        engagement_id, summary.terminal_reason
                    ),
                )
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
        return await review_wave(cast(Any, self), engagement_id, completed_wave)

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
