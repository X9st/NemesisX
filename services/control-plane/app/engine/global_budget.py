"""Atomic task-level global token/step counters and budget decisions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.engine.llm_types import LLMUsage
from app.engine.state import CheckpointStateSnapshot

TOKEN_BUDGET_REASON = "TOKEN_BUDGET_EXCEEDED"
STEP_BUDGET_REASON = "MAX_STEPS_EXCEEDED"
BUDGET_REASONS: frozenset[str] = frozenset({TOKEN_BUDGET_REASON, STEP_BUDGET_REASON})


@dataclass(slots=True)
class GlobalUsageCounters:
    budget_tokens_used: int = 0
    steps_used: int = 0


def apply_usage_to_snapshot(snapshot: CheckpointStateSnapshot, usage: LLMUsage) -> None:
    """Update per-branch usage counters mirrored into checkpoint events."""
    snapshot.branch_token_usage += usage.total_tokens
    snapshot.branch_input_tokens += usage.prompt_tokens
    snapshot.branch_cached_tokens += usage.cached_tokens
    snapshot.branch_output_tokens += usage.completion_tokens


async def accrue_global_usage(
    session_factory: async_sessionmaker[AsyncSession],
    engagement_id: uuid.UUID,
    usage: LLMUsage,
    *,
    count_budget: bool = True,
) -> GlobalUsageCounters:
    """Atomically add LLM usage to the engagement display and budget counters."""
    prompt = int(usage.prompt_tokens)
    cached = int(usage.cached_tokens)
    completion = int(usage.completion_tokens)
    total = int(usage.total_tokens)
    budget_delta = total if count_budget else 0
    statement = text(
        """
        UPDATE engagements
        SET token_usage = jsonb_build_object(
                'prompt_tokens', COALESCE((token_usage->>'prompt_tokens')::bigint, 0) + :prompt,
                'input_tokens', COALESCE((token_usage->>'input_tokens')::bigint, 0) + :prompt,
                'cached_tokens', COALESCE((token_usage->>'cached_tokens')::bigint, 0) + :cached,
                'completion_tokens',
                    COALESCE((token_usage->>'completion_tokens')::bigint, 0) + :completion,
                'output_tokens',
                    COALESCE((token_usage->>'output_tokens')::bigint, 0) + :completion,
                'total_tokens', COALESCE((token_usage->>'total_tokens')::bigint, 0) + :total
            ),
            budget_tokens_used = budget_tokens_used + :budget_delta
        WHERE id = :engagement_id
        RETURNING budget_tokens_used, steps_used
        """
    )
    async with session_factory() as session:
        row = (
            await session.execute(
                statement,
                {
                    "engagement_id": engagement_id,
                    "prompt": prompt,
                    "cached": cached,
                    "completion": completion,
                    "total": total,
                    "budget_delta": budget_delta,
                },
            )
        ).one_or_none()
        await session.commit()
    if row is None:
        return GlobalUsageCounters()
    return GlobalUsageCounters(
        budget_tokens_used=int(row[0] or 0),
        steps_used=int(row[1] or 0),
    )


async def record_global_step(
    session_factory: async_sessionmaker[AsyncSession],
    engagement_id: uuid.UUID,
) -> GlobalUsageCounters:
    """Atomically increment the task-level executed tool-step counter."""
    statement = text(
        """
        UPDATE engagements
        SET steps_used = steps_used + 1
        WHERE id = :engagement_id
        RETURNING budget_tokens_used, steps_used
        """
    )
    async with session_factory() as session:
        row = (await session.execute(statement, {"engagement_id": engagement_id})).one_or_none()
        await session.commit()
    if row is None:
        return GlobalUsageCounters()
    return GlobalUsageCounters(
        budget_tokens_used=int(row[0] or 0),
        steps_used=int(row[1] or 0),
    )


async def read_global_counters(
    session_factory: async_sessionmaker[AsyncSession],
    engagement_id: uuid.UUID,
) -> GlobalUsageCounters | None:
    statement = text(
        "SELECT budget_tokens_used, steps_used FROM engagements WHERE id = :engagement_id"
    )
    async with session_factory() as session:
        row = (await session.execute(statement, {"engagement_id": engagement_id})).one_or_none()
    if row is None:
        return None
    return GlobalUsageCounters(
        budget_tokens_used=int(row[0] or 0),
        steps_used=int(row[1] or 0),
    )


def exceeded_reason(
    counters: GlobalUsageCounters | None,
    *,
    max_steps: int | None,
    max_tokens: int | None,
) -> str | None:
    if counters is None:
        return None
    if max_steps is not None and counters.steps_used >= max_steps:
        return STEP_BUDGET_REASON
    if max_tokens is not None and counters.budget_tokens_used >= max_tokens:
        return TOKEN_BUDGET_REASON
    return None


async def check_budget_exceeded(
    session_factory: async_sessionmaker[AsyncSession],
    engagement_id: uuid.UUID,
    *,
    max_steps: int | None,
    max_tokens: int | None,
) -> str | None:
    counters = await read_global_counters(session_factory, engagement_id)
    return exceeded_reason(counters, max_steps=max_steps, max_tokens=max_tokens)


def serialize_counters(counters: GlobalUsageCounters | None) -> dict[str, Any] | None:
    if counters is None:
        return None
    return {
        "budget_tokens_used": counters.budget_tokens_used,
        "steps_used": counters.steps_used,
    }
