"""Orchestrator mixin for task-level global budget accounting and stop-loss."""

from __future__ import annotations

import uuid
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CheckpointNodeType, EngagementStatus, ExplorationBranchStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.exploration import cancel_pending_branches, mark_branch_status
from app.engine.fork_service import snapshot_from_node
from app.engine.global_budget import (
    BUDGET_REASONS,
    GlobalUsageCounters,
    accrue_global_usage,
    apply_usage_to_snapshot,
    check_budget_exceeded,
    record_global_step,
)
from app.engine.llm_router import LLMResponse
from app.engine.orchestrator_types import RunSummary
from app.engine.state import MAX_WORKING_MEMORY_CHARS


class OrchestratorBudgetMixin:
    _session_factory: Any
    _config: Any
    _save_checkpoint: Any
    _emit_status: Any
    _wrapup: Any

    async def _accrue_usage(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: Any,
        response: LLMResponse,
        *,
        count_budget: bool = True,
    ) -> GlobalUsageCounters:
        apply_usage_to_snapshot(snapshot, response.usage)
        counters = await accrue_global_usage(
            self._session_factory,
            engagement.id,
            response.usage,
            count_budget=count_budget,
        )
        await session.refresh(
            engagement,
            attribute_names=["token_usage", "steps_used", "budget_tokens_used"],
        )
        return counters

    async def _record_step(
        self, session: AsyncSession, engagement: Engagement
    ) -> GlobalUsageCounters:
        counters = await record_global_step(self._session_factory, engagement.id)
        await session.refresh(
            engagement, attribute_names=["steps_used", "budget_tokens_used"]
        )
        return counters

    async def _budget_reason(
        self,
        engagement_id: uuid.UUID,
        *,
        max_steps: int | None,
        max_tokens: int | None,
    ) -> str | None:
        return await check_budget_exceeded(
            self._session_factory,
            engagement_id,
            max_steps=max_steps,
            max_tokens=max_tokens,
        )

    async def _handle_budget_limit(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: Any,
        parent_id: uuid.UUID | None,
        branch_name: str,
        summary: RunSummary,
        *,
        reason: str,
        run_steps: int,
    ) -> RunSummary:
        if branch_name == "main":
            return cast(
                RunSummary,
                await self._wrapup(
                    session,
                    engagement,
                    snapshot,
                    parent_id,
                    branch_name,
                    summary,
                    reason=reason,
                    steps_this_run=run_steps,
                ),
            )
        node_id = await self._save_checkpoint(
            session,
            engagement,
            parent_id,
            branch_name,
            CheckpointNodeType.COMPACTION,
            snapshot,
            {
                "wrapup": True,
                "reason": reason,
                "scope": "global_budget",
                "step_count": snapshot.step_count,
                "run_steps": run_steps,
            },
        )
        await mark_branch_status(
            session,
            engagement_id=engagement.id,
            branch_name=branch_name,
            status=ExplorationBranchStatus.PAUSED,
            summary=f"全局预算上限已达（{reason}），分支已暂停",
        )
        await session.commit()
        summary.status = "BRANCH_PAUSED"
        summary.terminal_reason = reason
        summary.steps_executed = run_steps
        summary.final_checkpoint_id = str(node_id)
        summary.final_summary = f"Global budget limit reached ({reason}); branch paused."
        return summary

    async def _finalize_global_budget(
        self, engagement_id: uuid.UUID, reason: str
    ) -> RunSummary:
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
                EngagementStatus.COMPLETED,
                EngagementStatus.FAILED,
                EngagementStatus.CANCELLED,
                EngagementStatus.ARCHIVED,
            }:
                return RunSummary(
                    engagement_id=str(engagement_id),
                    branch_name="main",
                    status="COMPLETED",
                    terminal_reason=engagement.terminal_reason,
                    final_summary=engagement.terminal_reason or "already terminal",
                )
            latest = await session.scalar(
                select(CheckpointNode)
                .where(
                    CheckpointNode.engagement_id == engagement_id,
                    CheckpointNode.branch_name == "main",
                )
                .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
                .limit(1)
            )
            snapshot = snapshot_from_node(latest)
            remaining = "; ".join(snapshot.active_goals) or "none"
            snapshot.working_memory_summary = (
                f"Wrap-up ({reason}) after {snapshot.step_count} steps. "
                f"Remaining goals: {remaining}. {snapshot.working_memory_summary}"
            )[-MAX_WORKING_MEMORY_CHARS:]
            node_id = await self._save_checkpoint(
                session,
                engagement,
                latest.id if latest is not None else None,
                "main",
                CheckpointNodeType.COMPACTION,
                snapshot,
                {
                    "wrapup": True,
                    "reason": reason,
                    "scope": "global_budget",
                    "step_count": snapshot.step_count,
                },
            )
            await cancel_pending_branches(
                session,
                engagement_id,
                reason="全局预算上限已触达，待执行分支已停止",
            )
            engagement.status = EngagementStatus.COMPLETED
            engagement.terminal_reason = reason
            await session.commit()
            await self._emit_status(engagement, "main")
            return RunSummary(
                engagement_id=str(engagement_id),
                branch_name="main",
                status="COMPLETED",
                terminal_reason=reason,
                steps_executed=snapshot.step_count,
                final_checkpoint_id=str(node_id),
                final_summary=snapshot.working_memory_summary,
            )

    @staticmethod
    def _is_budget_reason(reason: str | None) -> bool:
        return reason in BUDGET_REASONS
