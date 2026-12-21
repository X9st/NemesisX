"""Orchestrator mixin: branch preparation, budgets and terminal transitions."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.domain.enums import CheckpointNodeType, EngagementStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.engine.fork_service import snapshot_from_node
from app.engine.llm_router import LLMResponse
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary
from app.engine.runner_bridge import RunnerGateway
from app.engine.state import CheckpointStateSnapshot
from app.events import (
    EVENT_CHECKPOINT_CREATED,
    EVENT_ENGAGEMENT_STATUS,
    EventBus,
)
from app.events.types import utc_now_iso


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
            return snapshot_from_node(latest), latest.id, resolved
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

    def _effective_limits(self, engagement: Engagement) -> tuple[int, int, int]:
        safety = engagement.safety_policy if isinstance(engagement.safety_policy, dict) else {}
        max_steps = int(safety.get("max_steps", self._config.max_steps))
        max_tokens = int(safety.get("max_tokens", self._config.max_tokens))
        context_window = int(
            safety.get("context_window_tokens", self._config.context_window_tokens)
        )
        return max(1, max_steps), max(1, max_tokens), max(1, context_window)

    @staticmethod
    def _add_usage(
        snapshot: CheckpointStateSnapshot, engagement: Engagement, response: LLMResponse
    ) -> None:
        total = response.usage.total_tokens
        snapshot.branch_token_usage += total
        usage = dict(engagement.token_usage or {})
        usage["prompt_tokens"] = int(usage.get("prompt_tokens", 0)) + response.usage.prompt_tokens
        usage["completion_tokens"] = (
            int(usage.get("completion_tokens", 0)) + response.usage.completion_tokens
        )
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
    ) -> RunSummary:
        remaining = "; ".join(snapshot.active_goals) or "none"
        snapshot.working_memory_summary = (
            f"Wrap-up ({reason}) after {snapshot.step_count} steps. "
            f"Remaining goals: {remaining}. {snapshot.working_memory_summary}"
        )[:4000]
        node_id = await self._save_checkpoint(
            session,
            engagement,
            parent_id,
            branch_name,
            CheckpointNodeType.COMPACTION,
            snapshot,
            {"wrapup": True, "reason": reason, "step_count": snapshot.step_count},
        )
        engagement.status = EngagementStatus.COMPLETED
        engagement.terminal_reason = reason
        await session.commit()
        await self._emit_status(engagement, branch_name)
        summary.status = "COMPLETED"
        summary.terminal_reason = reason
        summary.steps_executed = snapshot.step_count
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
            if engagement is not None:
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
    ) -> RunSummary:
        engagement.status = EngagementStatus.FAILED
        engagement.terminal_reason = terminal_reason
        await session.commit()
        await self._emit_status(engagement, "main")
        summary.status = "FAILED"
        summary.terminal_reason = terminal_reason
        summary.final_summary = detail[:500]
        return summary


def checkpoint_event_data(node: CheckpointNode) -> dict[str, Any]:
    """Serialize a checkpoint node for the ``checkpoint.created`` event."""
    created_at = node.created_at
    return {
        "id": str(node.id),
        "engagement_id": str(node.engagement_id),
        "parent_id": str(node.parent_id) if node.parent_id is not None else None,
        "branch_name": node.branch_name,
        "node_type": node.node_type.value,
        "state_snapshot": node.state_snapshot,
        "payload": node.payload,
        "created_at": created_at.isoformat() if created_at is not None else utc_now_iso(),
    }
