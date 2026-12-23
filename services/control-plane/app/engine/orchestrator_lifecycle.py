"""Orchestrator mixin: branch preparation, budgets and terminal transitions."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.domain.enums import (
    CheckpointNodeType,
    EngagementStatus,
    ExplorationBranchStatus,
)
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.services.planning_service import active_constraints_memory_text
from app.engine.checkpoint_events import checkpoint_event_data
from app.engine.exploration import (
    CHILD_DISPATCH_FORBIDDEN_MESSAGE,
    CHILD_ZERO_TOOL_FEEDBACK,
    BranchSpec,
    assign_branch_names,
    cancel_pending_branches,
    count_auto_branches,
    create_exploration_branches,
    derive_branch_specs,
    effective_max_branches,
    has_unfinished_branches,
    mark_branch_status,
    prepare_branch_specs,
)
from app.engine.fork_service import snapshot_from_node
from app.engine.llm_router import LLMResponse
from app.engine.orchestrator_guards import (
    FINALIZE_SELF_CHECK_NOTE,
    append_feedback,
    has_explicit_blocker,
    needs_finalize_self_check,
)
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary
from app.engine.runner_bridge import RunnerGateway
from app.engine.state import (
    MAX_WORKING_MEMORY_CHARS,
    CheckpointStateSnapshot,
    apply_resume_context,
)
from app.engine.wave_planning import snapshot_clue_preview
from app.events import (
    EVENT_CHECKPOINT_CREATED,
    EVENT_ENGAGEMENT_STATUS,
    EventBus,
)


class OrchestratorLifecycleMixin:
    _session_factory: Any
    _gateway: RunnerGateway
    _config: OrchestratorConfig
    _events: EventBus | None

    async def _publish_event(
        self,
        engagement: Engagement,
        event_type: str,
        data: dict[str, Any],
    ) -> None:
        events = self._events
        if events is None:
            return
        try:
            await events.publish(
                str(engagement.id),
                event_type,
                data,
                workspace_id=str(engagement.workspace_id),
            )
        except Exception:  # pragma: no cover - events must never break a run
            return

    async def _emit_checkpoint(self, engagement: Engagement, node: CheckpointNode) -> None:
        await self._publish_event(
            engagement,
            EVENT_CHECKPOINT_CREATED,
            checkpoint_event_data(node),
        )

    async def _emit_status(self, engagement: Engagement, branch: str = "main") -> None:
        await self._publish_event(
            engagement,
            EVENT_ENGAGEMENT_STATUS,
            {
                "status": engagement.status.value,
                "terminal_reason": engagement.terminal_reason,
                "branch": branch,
                "operation_mode": engagement.operation_mode.value,
                "token_usage": dict(engagement.token_usage or {}),
            },
        )

    async def _prepare_branch(
        self,
        session: AsyncSession,
        engagement: Engagement,
        *,
        start_checkpoint_id: uuid.UUID | None,
        branch_name: str | None,
        extensions_payload: dict[str, Any] | None = None,
    ) -> tuple[CheckpointStateSnapshot, uuid.UUID, str]:
        if start_checkpoint_id is not None:
            node = await session.get(CheckpointNode, start_checkpoint_id)
            if node is None or node.engagement_id != engagement.id:
                raise NotFoundError("Checkpoint not found")
            snapshot = snapshot_from_node(node)
            resolved = node.branch_name
            return snapshot, node.id, resolved

        resolved = (branch_name or "main").strip() or "main"
        latest = await session.scalar(
            select(CheckpointNode)
            .where(
                CheckpointNode.engagement_id == engagement.id,
                CheckpointNode.branch_name == resolved,
            )
            .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
            .limit(1)
        )
        if latest is not None:
            snapshot = snapshot_from_node(latest)
            apply_resume_context(snapshot)
            return snapshot, latest.id, resolved
        snapshot = CheckpointStateSnapshot(
            active_goals=[engagement.description or f"Assess {engagement.name}"],
            working_memory_summary=f"Engagement {engagement.name} initialized",
        )
        root = CheckpointNode(
            engagement_id=engagement.id,
            parent_id=None,
            branch_name=resolved,
            node_type=CheckpointNodeType.PLAN,
            state_snapshot=snapshot.model_dump(mode="json"),
            payload={
                "root": True,
                "operation_mode": engagement.operation_mode.value,
                **(extensions_payload or {}),
            },
        )
        session.add(root)
        await session.flush()
        await session.commit()
        await self._emit_checkpoint(engagement, root)
        return snapshot, root.id, resolved

    async def _fork_instruction(
        self,
        session: AsyncSession,
        engagement_id: uuid.UUID,
        checkpoint_id: uuid.UUID | None,
    ) -> str:
        if checkpoint_id is None:
            return ""
        node = await session.get(CheckpointNode, checkpoint_id)
        if node is None or node.engagement_id != engagement_id:
            return ""
        if node.node_type is CheckpointNodeType.HUMAN_INTERVENTION and isinstance(
            node.payload, dict
        ):
            return str(node.payload.get("instruction_override") or "")
        return ""

    def _effective_limits(
        self, engagement: Engagement
    ) -> tuple[int | None, int | None, int]:
        safety = engagement.safety_policy if isinstance(engagement.safety_policy, dict) else {}
        raw_steps: object = safety.get("max_steps", self._config.max_steps)
        parsed_steps = self._config.max_steps
        if isinstance(raw_steps, (int, float, str)) and not isinstance(raw_steps, bool):
            try:
                parsed_steps = int(raw_steps)
            except ValueError:
                parsed_steps = self._config.max_steps
        max_steps: int | None = parsed_steps if parsed_steps > 0 else None
        raw_budget: object = safety.get("token_budget")
        if raw_budget is None:
            raw_budget = safety.get("max_tokens")
        if raw_budget is None:
            raw_budget = self._config.max_tokens
        max_tokens: int | None = None
        parsed_budget = 0
        if isinstance(raw_budget, (int, float, str)) and not isinstance(raw_budget, bool):
            try:
                parsed_budget = int(raw_budget)
            except ValueError:
                parsed_budget = 0
        if parsed_budget > 0:
            max_tokens = parsed_budget
        context_window = int(
            safety.get("context_window_tokens", self._config.context_window_tokens)
        )
        return max_steps, max_tokens, max(1, context_window)

    @staticmethod
    def _add_usage(
        snapshot: CheckpointStateSnapshot, engagement: Engagement, response: LLMResponse
    ) -> None:
        total = response.usage.total_tokens
        prompt = response.usage.prompt_tokens
        cached = response.usage.cached_tokens
        completion = response.usage.completion_tokens
        snapshot.branch_token_usage += total
        snapshot.branch_input_tokens += prompt
        snapshot.branch_cached_tokens += cached
        snapshot.branch_output_tokens += completion
        usage = dict(engagement.token_usage or {})
        prompt_total = int(usage.get("prompt_tokens", usage.get("input_tokens", 0))) + prompt
        cached_total = int(usage.get("cached_tokens", 0)) + cached
        completion_total = (
            int(usage.get("completion_tokens", usage.get("output_tokens", 0))) + completion
        )
        usage["prompt_tokens"] = prompt_total
        usage["input_tokens"] = prompt_total
        usage["cached_tokens"] = cached_total
        usage["completion_tokens"] = completion_total
        usage["output_tokens"] = completion_total
        usage["total_tokens"] = int(usage.get("total_tokens", 0)) + total
        engagement.token_usage = usage

    async def _save_checkpoint(
        self,
        session: AsyncSession,
        engagement: Engagement,
        parent_id: uuid.UUID | None,
        branch_name: str,
        node_type: CheckpointNodeType,
        snapshot: CheckpointStateSnapshot,
        payload: dict[str, Any],
    ) -> uuid.UUID:
        node = CheckpointNode(
            engagement_id=engagement.id,
            parent_id=parent_id,
            branch_name=branch_name,
            node_type=node_type,
            state_snapshot=snapshot.model_dump(mode="json"),
            payload=payload,
        )
        session.add(node)
        await session.flush()
        await self._emit_checkpoint(engagement, node)
        return node.id

    async def _finish_branch(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        parent_id: uuid.UUID | None,
        branch_name: str,
        summary: RunSummary,
        *,
        strategist_payload: dict[str, Any],
        action: str,
        dispatch_specs: list[BranchSpec],
        run_steps: int,
        max_steps: int | None,
        guard_used: bool,
        websocket_tool_available: bool = False,
    ) -> RunSummary | None:
        """Finalize a branch, dispatch exploration branches and drain the queue."""
        final_summary = str(
            strategist_payload.get("summary")
            or (
                "初始测绘完成，已派发探索方向"
                if action == "dispatch"
                else "engagement finalized"
            )
        )
        if (
            action == "finalize"
            and branch_name != "main"
            and run_steps == 0
            and not has_explicit_blocker(strategist_payload, final_summary)
        ):
            append_feedback(snapshot, CHILD_ZERO_TOOL_FEEDBACK)
            await self._save_checkpoint(
                session,
                engagement,
                parent_id,
                branch_name,
                CheckpointNodeType.PLAN,
                snapshot,
                {
                    "finalize_rejected": True,
                    "reason": "NO_TOOL_EXECUTION",
                    "feedback": CHILD_ZERO_TOOL_FEEDBACK,
                    "decision": strategist_payload,
                },
            )
            await session.commit()
            return None
        if (
            action == "finalize"
            and not guard_used
            and needs_finalize_self_check(
                snapshot,
                max_steps=max_steps,
                steps_this_run=run_steps,
                final_summary=final_summary,
            )
        ):
            reminder = FINALIZE_SELF_CHECK_NOTE.format(
                steps=run_steps, max_steps=max_steps or "∞"
            )
            memory = snapshot.working_memory_summary or ""
            snapshot.working_memory_summary = (
                f"{memory}\n{reminder}" if memory else reminder
            ).strip()[-MAX_WORKING_MEMORY_CHARS:]
            await self._save_checkpoint(
                session,
                engagement,
                parent_id,
                branch_name,
                CheckpointNodeType.PLAN,
                snapshot,
                {
                    "finalize_rejected": True,
                    "reason": "SELF_CHECK_REQUIRED",
                    "decision": strategist_payload,
                },
            )
            await session.commit()
            return None
        evidence_snapshot = snapshot.model_copy(deep=True)
        branch_specs: list[BranchSpec] = []
        rejection: str | None = None
        max_branches = effective_max_branches(engagement, self._config.max_branches)
        if dispatch_specs:
            if branch_name != "main":
                rejection = CHILD_DISPATCH_FORBIDDEN_MESSAGE
            else:
                branch_specs, rejection = await prepare_branch_specs(
                    session,
                    engagement=engagement,
                    specs=dispatch_specs,
                    max_branches=max_branches,
                )
        elif branch_name == "main" and await count_auto_branches(session, engagement.id) == 0:
            derived = derive_branch_specs(
                evidence_snapshot,
                websocket_tool_available=websocket_tool_available,
                has_auth_context=bool(snapshot.auth_context),
            )
            if len(derived) >= 2:
                branch_specs, _ = await prepare_branch_specs(
                    session,
                    engagement=engagement,
                    specs=derived,
                    max_branches=max_branches,
                )
        if rejection:
            append_feedback(snapshot, rejection)
            await self._save_checkpoint(
                session,
                engagement,
                parent_id,
                branch_name,
                CheckpointNodeType.PLAN,
                snapshot,
                {
                    "dispatch_rejected": True,
                    "reason": "BRANCH_DISPATCH_REJECTED",
                    "feedback": rejection,
                    "decision": strategist_payload,
                },
            )
            await session.commit()
            return None
        if branch_specs and action != "dispatch":
            final_summary = (
                f"初始测绘完成，自动派发 {len(branch_specs)} 个探索方向："
                + "、".join(spec.title for spec in branch_specs)
            )
        if branch_specs:
            assign_branch_names(branch_specs)
        if final_summary:
            snapshot.working_memory_summary = final_summary[:4000]
        branch_titles = [spec.title for spec in branch_specs]
        dispatched_details = [
            {
                "title": spec.title,
                "branch_name": spec.branch_name,
                "objective": spec.objective,
                "wave": 1,
            }
            for spec in branch_specs
        ]
        plan_payload: dict[str, Any] = {
            "finalized": True,
            "summary": final_summary,
            "decision": strategist_payload,
        }
        if branch_titles:
            plan_payload["dispatched_branches"] = branch_titles
        if branch_name == "main":
            plan_payload.update(
                {
                    "wave": 1,
                    "plan_round": 1,
                    "wave_review": False,
                    "new_clues": snapshot_clue_preview(evidence_snapshot),
                    "dispatched_details": dispatched_details,
                }
            )
        parent_id = await self._save_checkpoint(
            session,
            engagement,
            parent_id,
            branch_name,
            CheckpointNodeType.PLAN,
            snapshot,
            plan_payload,
        )
        created_branches = []
        if branch_specs:
            rules_text = await active_constraints_memory_text(session, engagement.id)
            created_branches = await create_exploration_branches(
                session,
                engagement=engagement,
                source_snapshot=evidence_snapshot,
                parent_checkpoint_id=parent_id,
                specs=branch_specs,
                wave=1,
                rules_text=rules_text,
            )
            for item in created_branches:
                await self._emit_checkpoint(engagement, item.checkpoint)
        await mark_branch_status(
            session,
            engagement_id=engagement.id,
            branch_name=branch_name,
            status=ExplorationBranchStatus.COMPLETED,
            summary=final_summary,
        )
        has_pending = bool(created_branches) or await has_unfinished_branches(
            session, engagement.id
        )
        summary.status = "COMPLETED"
        summary.final_summary = final_summary
        summary.steps_executed = snapshot.step_count
        summary.final_checkpoint_id = str(parent_id)
        if branch_name != "main":
            # Worker branches never finalize the engagement; the Planner wave
            # review decides whether to dispatch another wave or converge.
            engagement.status = EngagementStatus.RUNNING
            engagement.terminal_reason = None
            await session.commit()
            return summary
        if has_pending:
            engagement.status = EngagementStatus.RUNNING
            engagement.terminal_reason = None
            await session.commit()
            return summary
        engagement.status = EngagementStatus.COMPLETED
        engagement.terminal_reason = None
        await session.commit()
        await self._emit_status(engagement, branch_name)
        return summary

    # -- tools & observations ---------------------------------------------

    async def _wrapup(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        parent_id: uuid.UUID | None,
        branch_name: str,
        summary: RunSummary,
        *,
        reason: str,
        steps_this_run: int | None = None,
    ) -> RunSummary:
        remaining = "; ".join(snapshot.active_goals) or "none"
        display_steps = snapshot.step_count if steps_this_run is None else steps_this_run
        snapshot.working_memory_summary = (
            f"Wrap-up ({reason}) after {display_steps} steps. "
            f"Remaining goals: {remaining}. {snapshot.working_memory_summary}"
        )[-MAX_WORKING_MEMORY_CHARS:]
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
                "step_count": snapshot.step_count,
                "run_steps": display_steps,
            },
        )
        await mark_branch_status(
            session,
            engagement_id=engagement.id,
            branch_name=branch_name,
            status=ExplorationBranchStatus.PAUSED,
        )
        engagement.status = EngagementStatus.COMPLETED
        engagement.terminal_reason = reason
        await session.commit()
        await self._emit_status(engagement, branch_name)
        summary.status = "COMPLETED"
        summary.terminal_reason = reason
        summary.steps_executed = display_steps
        summary.final_checkpoint_id = str(node_id)
        summary.final_summary = snapshot.working_memory_summary
        return summary

    async def _finalize_cancel(
        self, engagement_id: uuid.UUID, branch_name: str, summary: RunSummary
    ) -> None:
        cancelled = 0
        try:
            cancelled = await self._gateway.cancel_engagement(str(engagement_id), "USER_CANCELLED")
        except Exception:
            pass
        async with self._session_factory() as session:
            engagement = await session.get(Engagement, engagement_id)
            if engagement is not None and engagement.status is EngagementStatus.PAUSED:
                summary.status = "PAUSED"
                summary.terminal_reason = engagement.terminal_reason or "PAUSED"
                return
            if engagement is not None and engagement.status not in {
                EngagementStatus.COMPLETED,
                EngagementStatus.FAILED,
                EngagementStatus.ARCHIVED,
            }:
                engagement.status = EngagementStatus.CANCELLED
                engagement.terminal_reason = "USER_CANCELLED"
                latest = await session.scalar(
                    select(CheckpointNode)
                    .where(
                        CheckpointNode.engagement_id == engagement_id,
                        CheckpointNode.branch_name == branch_name,
                    )
                    .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
                    .limit(1)
                )
                snapshot = snapshot_from_node(latest)
                cancel_node = CheckpointNode(
                    engagement_id=engagement_id,
                    parent_id=latest.id if latest is not None else None,
                    branch_name=branch_name,
                    node_type=CheckpointNodeType.PLAN,
                    state_snapshot=snapshot.model_dump(mode="json"),
                    payload={"cancelled": True, "cancelled_tasks": cancelled},
                )
                session.add(cancel_node)
                await session.flush()
                await mark_branch_status(
                    session,
                    engagement_id=engagement_id,
                    branch_name=branch_name,
                    status=ExplorationBranchStatus.CANCELLED,
                    summary="任务已取消，分支执行被中断",
                )
                await cancel_pending_branches(
                    session, engagement_id, reason="任务已取消，待执行分支已清理"
                )
                await session.commit()
                await self._emit_checkpoint(engagement, cancel_node)
                await self._emit_status(engagement, branch_name)
        summary.status = "CANCELLED"
        summary.terminal_reason = "USER_CANCELLED"

    async def _fail_engagement(
        self,
        session: AsyncSession,
        engagement: Engagement,
        summary: RunSummary,
        terminal_reason: str,
        detail: str,
        *,
        branch_name: str = "main",
    ) -> RunSummary:
        engagement.status = EngagementStatus.FAILED
        engagement.terminal_reason = terminal_reason
        await mark_branch_status(
            session,
            engagement_id=engagement.id,
            branch_name=branch_name,
            status=ExplorationBranchStatus.FAILED,
        )
        await session.commit()
        await self._emit_status(engagement, "main")
        summary.status = "FAILED"
        summary.terminal_reason = terminal_reason
        summary.final_summary = detail[:500]
        return summary
