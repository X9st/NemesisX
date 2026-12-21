"""Controlled-concurrency execution of planner-dispatched exploration branches."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, cast

from sqlalchemy import select

from app.domain.enums import EngagementStatus, ExplorationBranchStatus
from app.domain.models.engagement import Engagement
from app.domain.models.exploration import ExplorationBranch
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary


class OrchestratorQueueMixin:
    """Drains the exploration branch queue with an asyncio.Semaphore limit."""

    _session_factory: Any
    _config: OrchestratorConfig
    _emit_status: Any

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
                await self._run_branch_once(  # type: ignore[attr-defined]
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
        if last_summary.status == "COMPLETED" and last_summary.terminal_reason is None:
            await self._finalize_drained_queue(engagement_id)
        return last_summary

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
