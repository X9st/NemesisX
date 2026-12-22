"""Structured planning records: goals/constraints persistence, context and intake."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    CheckpointNodeType,
    ConstraintCategory,
    ConstraintEffect,
    GoalStatus,
)
from app.domain.models.engagement import CheckpointNode
from app.domain.models.planning import EngagementConstraint, EngagementGoal
from app.domain.services.scope_service import infer_auto_expand_scope

_SCOPE_HINT_RE = re.compile(r"域名|主机|测绘|范围|资产|站点|子域|端口|IP\b", re.IGNORECASE)
_QUOTA_HINT_RE = re.compile(r"最多|上限|不超过|配额|数量|收录.{0,8}\d+|最多收录|个以内")
_AUTH_HINT_RE = re.compile(r"账号|密码|Cookie|Token|凭证|登录|会话|Authorization", re.IGNORECASE)
_VULN_HINT_RE = re.compile(
    r"漏洞|SQL|XSS|SSRF|RCE|CSRF|越权|未授权|弱口令|注入|文件上传|命令执行",
    re.IGNORECASE,
)
_NEGATIVE_HINT_RE = re.compile(
    r"禁止|不得|不要|严禁|不允许|排除|除外|不能|不可|forbid|never|deny|do not",
    re.IGNORECASE,
)


@dataclass(slots=True)
class PlanningContext:
    """Enabled constraints + all goals rendered for Planner/Operator prompts."""

    goals: list[dict[str, Any]] = field(default_factory=list)
    constraints: list[dict[str, Any]] = field(default_factory=list)
    constraints_text: str = ""
    constraints_summary: str = "none"
    structured: bool = False

    @property
    def has_constraints(self) -> bool:
        return bool(self.constraints)


@dataclass(slots=True)
class GoalDraft:
    title: str
    vuln_class: str | None = None
    evidence_summary: str | None = None


@dataclass(slots=True)
class ConstraintDraft:
    effect: ConstraintEffect
    category: ConstraintCategory
    content: str


@dataclass(slots=True)
class IntakePlan:
    goals: list[GoalDraft] = field(default_factory=list)
    constraints: list[ConstraintDraft] = field(default_factory=list)
    used_fallback: bool = False
    auto_expand_scope: bool | None = None


def _clean_optional(value: Any, max_len: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned[:max_len] if cleaned else None


def classify_constraint_effect(content: str) -> ConstraintEffect:
    return (
        ConstraintEffect.DENY
        if _NEGATIVE_HINT_RE.search(content)
        else ConstraintEffect.ALLOW
    )


def classify_constraint_category(content: str) -> ConstraintCategory:
    if _QUOTA_HINT_RE.search(content):
        return ConstraintCategory.QUOTA
    if _SCOPE_HINT_RE.search(content):
        return ConstraintCategory.SCOPE
    if _AUTH_HINT_RE.search(content):
        return ConstraintCategory.AUTH
    if _VULN_HINT_RE.search(content):
        return ConstraintCategory.VULN_RULE
    return ConstraintCategory.GENERAL


def normalize_intake_plan(payload: dict[str, Any]) -> IntakePlan:
    """Validate the planner intake JSON into bounded goal/constraint drafts."""
    plan = IntakePlan()
    raw_auto_expand = payload.get("auto_expand_scope")
    if isinstance(raw_auto_expand, bool):
        plan.auto_expand_scope = raw_auto_expand
    seen_goals: set[str] = set()
    raw_goals = payload.get("goals")
    if isinstance(raw_goals, list):
        for item in raw_goals[:20]:
            if not isinstance(item, dict):
                continue
            title = " ".join(str(item.get("title") or "").split())[:300]
            if not title or title in seen_goals:
                continue
            seen_goals.add(title)
            plan.goals.append(
                GoalDraft(
                    title=title,
                    vuln_class=_clean_optional(item.get("vuln_class"), 80),
                    evidence_summary=_clean_optional(item.get("evidence_summary"), 2000),
                )
            )
    seen_constraints: set[tuple[str, str, str]] = set()
    raw_constraints = payload.get("constraints")
    if isinstance(raw_constraints, list):
        for item in raw_constraints[:30]:
            if not isinstance(item, dict):
                continue
            content = " ".join(str(item.get("content") or "").split())[:4000]
            if not content:
                continue
            raw_effect = str(item.get("effect") or "").strip().upper()
            if raw_effect in {e.value for e in ConstraintEffect}:
                effect = ConstraintEffect(raw_effect)
            elif raw_effect in {"禁止", "拦截", "BLOCK"}:
                effect = ConstraintEffect.DENY
            elif raw_effect in {"允许", "放行"}:
                effect = ConstraintEffect.ALLOW
            else:
                effect = classify_constraint_effect(content)
            raw_category = str(item.get("category") or "").strip().lower()
            try:
                category = ConstraintCategory(raw_category)
            except ValueError:
                category = classify_constraint_category(content)
            key = (effect.value, category.value, content)
            if key in seen_constraints:
                continue
            seen_constraints.add(key)
            plan.constraints.append(ConstraintDraft(effect, category, content))
    return plan


def build_fallback_intake(description: str | None, note: str | None) -> IntakePlan:
    """Deterministic fallback when the planner returns no structured entries."""
    plan = IntakePlan(used_fallback=True)
    plan.auto_expand_scope = infer_auto_expand_scope(description, note)
    desc = (description or "").strip()
    if desc:
        lines = [line.strip(" -•\t") for line in desc.splitlines() if line.strip()]
        for line in (lines or [desc])[:5]:
            title = " ".join(line.split())[:300]
            if title:
                plan.goals.append(GoalDraft(title=title))
    note_text = (note or "").strip()
    if note_text:
        for line in [item.strip() for item in note_text.splitlines() if item.strip()][:20]:
            content = " ".join(line.split())[:4000]
            plan.constraints.append(
                ConstraintDraft(
                    effect=classify_constraint_effect(content),
                    category=classify_constraint_category(content),
                    content=content,
                )
            )
    return plan


async def persist_intake_plan(
    session: AsyncSession,
    *,
    engagement_id: uuid.UUID,
    plan: IntakePlan,
) -> tuple[list[EngagementGoal], list[EngagementConstraint]]:
    goal_rows = [
        EngagementGoal(
            engagement_id=engagement_id,
            title=draft.title,
            vuln_class=draft.vuln_class,
            status=GoalStatus.PENDING,
            evidence_summary=draft.evidence_summary,
        )
        for draft in plan.goals
    ]
    constraint_rows = [
        EngagementConstraint(
            engagement_id=engagement_id,
            effect=draft.effect,
            category=draft.category,
            content=draft.content,
            enabled=True,
        )
        for draft in plan.constraints
    ]
    session.add_all(goal_rows)
    session.add_all(constraint_rows)
    await session.flush()
    return goal_rows, constraint_rows


async def planning_intake_completed(
    session: AsyncSession, engagement_id: uuid.UUID
) -> bool:
    """True once intake ran (marker checkpoint) or goals/constraints already exist."""
    payloads = (
        (
            await session.execute(
                select(CheckpointNode.payload).where(
                    CheckpointNode.engagement_id == engagement_id,
                    CheckpointNode.branch_name == "main",
                )
            )
        )
        .scalars()
        .all()
    )
    if any(
        isinstance(item, dict) and item.get("planning_intake") is True for item in payloads
    ):
        return True
    goals_count = await session.scalar(
        select(func.count())
        .select_from(EngagementGoal)
        .where(EngagementGoal.engagement_id == engagement_id)
    )
    constraints_count = await session.scalar(
        select(func.count())
        .select_from(EngagementConstraint)
        .where(EngagementConstraint.engagement_id == engagement_id)
    )
    return int(goals_count or 0) + int(constraints_count or 0) > 0


async def load_planning_context(
    session: AsyncSession, engagement_id: uuid.UUID
) -> PlanningContext:
    """Load fresh goal/constraint rows; only enabled constraints enter prompts."""
    goals = list(
        (
            await session.execute(
                select(EngagementGoal)
                .where(EngagementGoal.engagement_id == engagement_id)
                .order_by(EngagementGoal.created_at.asc(), EngagementGoal.id.asc())
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    constraints_total = int(
        await session.scalar(
            select(func.count())
            .select_from(EngagementConstraint)
            .where(EngagementConstraint.engagement_id == engagement_id)
        )
        or 0
    )
    constraints = list(
        (
            await session.execute(
                select(EngagementConstraint)
                .where(
                    EngagementConstraint.engagement_id == engagement_id,
                    EngagementConstraint.enabled.is_(True),
                )
                .order_by(
                    EngagementConstraint.created_at.asc(), EngagementConstraint.id.asc()
                )
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    goal_items = [
        {
            "title": row.title,
            "vuln_class": row.vuln_class,
            "status": row.status.value,
            "evidence_summary": row.evidence_summary,
        }
        for row in goals
    ]
    constraint_items = [
        {
            "effect": row.effect.value,
            "category": row.category.value,
            "content": row.content,
        }
        for row in constraints
    ]
    memory_text = "；".join(row.content.strip() for row in constraints if row.content.strip())
    summary_text = (
        "；".join(
            f"[{row.effect.value}][{row.category.value}] {row.content.strip()}"
            for row in constraints
            if row.content.strip()
        )[:4000]
        if constraints
        else "none"
    )
    return PlanningContext(
        goals=goal_items,
        constraints=constraint_items,
        constraints_text=memory_text[:4000],
        constraints_summary=summary_text,
        structured=bool(goal_items) or constraints_total > 0,
    )


async def active_constraints_memory_text(
    session: AsyncSession, engagement_id: uuid.UUID
) -> str:
    context = await load_planning_context(session, engagement_id)
    return context.constraints_text


async def create_plan_revision(
    session: AsyncSession,
    *,
    engagement_id: uuid.UUID,
    revision: dict[str, Any],
    actor_user_id: uuid.UUID | None = None,
) -> tuple[CheckpointNode, dict[str, Any]]:
    """Persist a PLAN_REVISION checkpoint for the next Planner review round."""
    latest = await session.scalar(
        select(CheckpointNode)
        .where(
            CheckpointNode.engagement_id == engagement_id,
            CheckpointNode.branch_name == "main",
        )
        .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
        .limit(1)
    )
    snapshot = (
        dict(latest.state_snapshot)
        if latest is not None and isinstance(latest.state_snapshot, dict)
        else {}
    )
    payload = {"plan_revision": True, **revision}
    if actor_user_id is not None:
        payload["actor_user_id"] = str(actor_user_id)
    node = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=latest.id if latest is not None else None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN_REVISION,
        state_snapshot=snapshot,
        payload=payload,
    )
    session.add(node)
    await session.flush()
    return node, payload


async def load_pending_plan_revisions(
    session: AsyncSession,
    engagement_id: uuid.UUID,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Plan revisions written after the latest regular PLAN checkpoint."""
    nodes = list(
        (
            await session.execute(
                select(CheckpointNode)
                .where(
                    CheckpointNode.engagement_id == engagement_id,
                    CheckpointNode.branch_name == "main",
                    CheckpointNode.node_type.in_(
                        [CheckpointNodeType.PLAN, CheckpointNodeType.PLAN_REVISION]
                    ),
                )
                .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    baseline: tuple[Any, str] | None = None
    pending: list[dict[str, Any]] = []
    for node in nodes:
        marker = (node.created_at, str(node.id))
        if node.node_type is CheckpointNodeType.PLAN:
            baseline = marker
            continue
        if baseline is not None and marker <= baseline:
            continue
        payload = dict(node.payload) if isinstance(node.payload, dict) else {}
        payload.setdefault("id", str(node.id))
        if node.created_at is not None:
            payload.setdefault("created_at", node.created_at.isoformat())
        pending.append(payload)
    return pending[-limit:]
