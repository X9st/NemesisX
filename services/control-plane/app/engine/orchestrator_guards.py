"""Branch-level anti-stall, blocker and shared-dedupe helpers for the orchestrator."""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CheckpointNodeType, EngagementStatus, ExplorationBranchStatus
from app.domain.models.engagement import Engagement
from app.domain.services.planning_service import (
    PlanningContext,
    build_fallback_intake,
    load_planning_context,
    normalize_intake_plan,
    persist_intake_plan,
    planning_intake_completed,
)
from app.domain.services.scope_service import (
    auto_expand_scope_hosts,
    extract_candidate_hosts,
    infer_auto_expand_scope,
)
from app.engine.exploration import (
    CHILD_DISPATCH_FORBIDDEN_MESSAGE,
    DUPLICATE_HINT_FALLBACK,
    mark_branch_status,
)
from app.engine.orchestrator_types import RunSummary
from app.engine.request_dedupe import FingerprintClaim, claim_request_fingerprint
from app.engine.state import MAX_WORKING_MEMORY_CHARS, CheckpointStateSnapshot

_BLOCKER_RE = re.compile(
    r"受阻|无可用|缺少.{0,8}(工具|凭证|权限|账号)|需(要)?登录|需登录后|"
    r"无法.{0,8}(测试|验证|继续|访问|探测|执行)|没有.{0,8}可用工具|"
    r"not available|requires?\s+(login|auth|credential)|blocked",
    re.IGNORECASE,
)
_UNEXPLORED_CLUE_RE = re.compile(
    r"(apiurl|base_?url|window\.[a-z_]*config|\.js\b|<script\b|swagger|openapi|"
    r"graphql|/admin\b|/login\b|前端\s*js|js\s*bundle|api\s*路由)",
    re.IGNORECASE,
)
FINALIZE_SELF_CHECK_NOTE = (
    "[系统自检] 当前仅执行 {steps}/{max_steps} 步，且上下文仍存在未探索的攻击面线索"
    "（如 apiURL、前端 JS、API 端点）。结束前必须确认：已拉取并解析全部前端 JS 提取 API 路由、"
    "已探测全部已发现 API 端点与鉴权机制、已覆盖授权允许的越权/未授权/注入测试面。"
    "请继续分配任务深入测试，不要仅凭首页结果交卷。"
)


def needs_finalize_self_check(
    snapshot: Any,
    *,
    max_steps: int | None,
    steps_this_run: int,
    final_summary: str,
) -> bool:
    """Return True when the planner tries to finalize with obvious clues left."""
    historical_steps = int(getattr(snapshot, "step_count", 0) or 0)
    if steps_this_run <= 0 and historical_steps <= 0:
        return False
    if steps_this_run > 8 and (max_steps is None or steps_this_run > int(max_steps * 0.5)):
        return False
    blob = (
        f"{getattr(snapshot, 'working_memory_summary', '') or ''}\n{final_summary or ''}"
    ).lower()
    return bool(_UNEXPLORED_CLUE_RE.search(blob))

CHILD_BRANCH_CONSTRAINT = (
    "【子探索分支约束】当前分支为子探索分支，禁止调用 dispatch 或继续派发子方向；"
    "请直接调用工具验证本分支目标。若确实无可用工具或受阻（如需要登录凭证），"
    "请在 finalize 载荷中提供 blocked_reason 后再结束。"
)
DUPLICATE_REQUEST_MESSAGE = "该请求已执行过，请转向新的路径或 JS 文件分析"


def append_feedback(snapshot: CheckpointStateSnapshot, message: str) -> None:
    """Append a system feedback line while keeping working memory bounded."""
    memory = (snapshot.working_memory_summary or "").strip()
    snapshot.working_memory_summary = (f"{memory}\n{message}" if memory else message)[
        -MAX_WORKING_MEMORY_CHARS:
    ]


def has_explicit_blocker(payload: dict[str, Any], summary: str) -> bool:
    raw = payload.get("blocked_reason")
    if isinstance(raw, str) and raw.strip():
        return True
    text = f"{summary} {payload.get('summary') or ''}"
    return bool(_BLOCKER_RE.search(text))


def build_effective_instruction(
    *,
    raw_note: str,
    human_instruction: str,
    branch_name: str,
) -> str:
    if raw_note and human_instruction:
        instruction = (
            f"【任务目标与规则】\n{raw_note}\n\n"
            f"【最新人工指令（优先遵循）】\n{human_instruction}"
        )
    else:
        instruction = human_instruction or raw_note
    if branch_name != "main":
        instruction = (
            f"{instruction}\n\n{CHILD_BRANCH_CONSTRAINT}"
            if instruction
            else CHILD_BRANCH_CONSTRAINT
        )
    return instruction


def duplicate_message_for_claim(claim: FingerprintClaim, branch_name: str) -> str:
    if claim.existing_branch and claim.existing_branch != branch_name:
        pointer = claim.existing_hint or DUPLICATE_HINT_FALLBACK
        checkpoint = (
            f"，检查点 {claim.existing_checkpoint_id}" if claim.existing_checkpoint_id else ""
        )
        return (
            f"{DUPLICATE_REQUEST_MESSAGE}；该请求已由分支 {claim.existing_branch}"
            f"{checkpoint} 执行并沉淀线索：{pointer}"
        )
    return DUPLICATE_REQUEST_MESSAGE


class OrchestratorGuardsMixin:
    _emit_status: Any
    _strategist: Any
    _accrue_usage: Any
    _save_checkpoint: Any
    _gateway: Any
    _other_active_run_checker: Any

    def _has_other_active_run(self, engagement_id: uuid.UUID) -> bool:
        checker = self._other_active_run_checker
        return bool(checker(engagement_id)) if callable(checker) else False

    async def _run_intake(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        parent_id: uuid.UUID,
        branch_name: str,
    ) -> tuple[CheckpointStateSnapshot, uuid.UUID]:
        """One-time Planner decomposition into structured goals/constraints."""
        if branch_name != "main":
            return snapshot, parent_id
        if await planning_intake_completed(session, engagement.id):
            return snapshot, parent_id
        description = (engagement.description or "").strip()
        note = ""
        if isinstance(engagement.safety_policy, dict):
            raw_note = engagement.safety_policy.get("note")
            if isinstance(raw_note, str):
                note = raw_note.strip()
        try:
            result = await self._strategist.decompose(
                engagement_name=engagement.name,
                description=description,
                note=note,
                operation_mode=engagement.operation_mode.value,
                workspace_id=engagement.workspace_id,
                engagement_id=engagement.id,
            )
            await self._accrue_usage(session, engagement, snapshot, result.response)
            usage = result.response.usage
            snapshot.branch_token_usage -= usage.total_tokens
            snapshot.branch_input_tokens -= usage.prompt_tokens
            snapshot.branch_cached_tokens -= usage.cached_tokens
            snapshot.branch_output_tokens -= usage.completion_tokens
            plan = normalize_intake_plan(
                result.payload if isinstance(result.payload, dict) else {}
            )
            if not plan.goals and not plan.constraints:
                plan = build_fallback_intake(description, note)
        except Exception:
            plan = build_fallback_intake(description, note)
        auto_expand = plan.auto_expand_scope
        if auto_expand is None:
            auto_expand = infer_auto_expand_scope(description, note)
        if auto_expand:
            safety = dict(engagement.safety_policy or {})
            safety["auto_expand_scope"] = True
            engagement.safety_policy = safety
        goals, constraints = await persist_intake_plan(
            session, engagement_id=engagement.id, plan=plan
        )
        summary = f"已登记 {len(constraints)} 条操作约束、{len(goals)} 条最终目标"
        payload = {
            "planning_intake": True,
            "summary": summary,
            "used_fallback": plan.used_fallback,
            "auto_expand_scope": bool(auto_expand),
            "registered_goals": [
                {
                    "title": row.title,
                    "vuln_class": row.vuln_class,
                    "status": row.status.value,
                }
                for row in goals
            ],
            "registered_constraints": [
                {
                    "effect": row.effect.value,
                    "category": row.category.value,
                    "content": row.content,
                }
                for row in constraints
            ],
        }
        new_parent = await self._save_checkpoint(
            session,
            engagement,
            parent_id,
            branch_name,
            CheckpointNodeType.PLAN,
            snapshot,
            payload,
        )
        await session.commit()
        return snapshot, new_parent

    async def _planning_context(
        self, session: AsyncSession, engagement_id: uuid.UUID
    ) -> PlanningContext:
        return await load_planning_context(session, engagement_id)

    async def _auto_expand_scope(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        result: dict[str, Any],
    ) -> bool:
        """Auto-add newly discovered hosts after scope/constraint filtering."""
        parts = [
            str(result.get("body") or ""),
            str(result.get("url") or ""),
            str(result.get("error") or ""),
        ]
        candidates = extract_candidate_hosts("\n".join(parts))
        if not candidates:
            return False
        expanded = await auto_expand_scope_hosts(session, engagement, candidates)
        if expanded.added_hosts:
            existing = set(snapshot.discovered_endpoint_ids)
            for asset_id in expanded.added_asset_ids:
                if str(asset_id) not in existing:
                    snapshot.discovered_endpoint_ids.append(str(asset_id))
                    existing.add(str(asset_id))
            existing_clues = {
                (str(item.get("kind")), str(item.get("value")))
                for item in snapshot.discovered_clues
                if isinstance(item, dict)
            }
            for host in expanded.added_hosts:
                if ("host", host) not in existing_clues:
                    snapshot.discovered_clues.append({"kind": "host", "value": host})
                    existing_clues.add(("host", host))
        return bool(expanded.added_rules)

    async def _sync_policy_to_all_runners(self, engagement_id: uuid.UUID) -> None:
        sync_all = getattr(self._gateway, "sync_policy_to_all_runners", None)
        if not callable(sync_all):
            return
        try:
            await sync_all(engagement_id=str(engagement_id))
        except Exception:
            return

    async def _claim_replay_request(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        *,
        request_key: str,
        branch_name: str,
        method: str,
        url: str,
        step_hash: str,
    ) -> tuple[bool, str, FingerprintClaim | None]:
        """Check snapshot + engagement-wide fingerprints before replay_http."""
        if step_hash in snapshot.attempted_action_hashes or (
            request_key in snapshot.attempted_request_keys
        ):
            return True, DUPLICATE_REQUEST_MESSAGE, None
        claim = await claim_request_fingerprint(
            session,
            engagement_id=engagement.id,
            request_key=request_key,
            branch_name=branch_name,
            method=method,
            url=url,
        )
        if not claim.claimed:
            return True, duplicate_message_for_claim(claim, branch_name), None
        return False, DUPLICATE_REQUEST_MESSAGE, claim

    async def _pause_branch_stalled(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        parent_id: uuid.UUID | None,
        branch_name: str,
        summary: RunSummary,
        *,
        reason: str,
        detail: str,
        run_steps: int,
        tool_name: str | None = None,
        repeat_count: int = 0,
    ) -> RunSummary:
        """Pause a stalled child branch (or the legacy main-branch stall path)."""
        parent_id = await self._save_checkpoint(
            session,
            engagement,
            parent_id,
            branch_name,
            CheckpointNodeType.PLAN,
            snapshot,
            {
                "stalled": True,
                "reason": reason,
                "repeat_count": repeat_count,
                "tool": tool_name,
                "feedback": detail,
            },
        )
        await mark_branch_status(
            session,
            engagement_id=engagement.id,
            branch_name=branch_name,
            status=ExplorationBranchStatus.PAUSED,
            summary=detail,
        )
        if branch_name != "main":
            await session.commit()
            summary.status = "BRANCH_PAUSED"
            summary.terminal_reason = reason
            summary.final_summary = detail
            summary.steps_executed = run_steps
            summary.final_checkpoint_id = str(parent_id)
            return summary
        engagement.status = EngagementStatus.PAUSED
        engagement.terminal_reason = "STALLED"
        await session.commit()
        await self._emit_status(engagement, branch_name)
        summary.status = "STALLED"
        summary.terminal_reason = "STALLED"
        summary.steps_executed = run_steps
        summary.final_checkpoint_id = str(parent_id)
        return summary


    async def _reject_child_dispatch(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        parent_id: uuid.UUID | None,
        branch_name: str,
        summary: RunSummary,
        *,
        strategist_payload: dict[str, Any],
        run_steps: int,
        rejection_count: int,
    ) -> tuple[RunSummary | None, uuid.UUID]:
        """Intercept dispatch on child branches and feed the constraint back."""
        append_feedback(snapshot, CHILD_DISPATCH_FORBIDDEN_MESSAGE)
        new_parent = await self._save_checkpoint(
            session,
            engagement,
            parent_id,
            branch_name,
            CheckpointNodeType.PLAN,
            snapshot,
            {
                "dispatch_rejected": True,
                "reason": "CHILD_BRANCH_DISPATCH_FORBIDDEN",
                "feedback": CHILD_DISPATCH_FORBIDDEN_MESSAGE,
                "decision": strategist_payload,
            },
        )
        await session.commit()
        if rejection_count >= 3:
            paused = await self._pause_branch_stalled(
                session,
                engagement,
                snapshot,
                new_parent,
                branch_name,
                summary,
                reason="DISPATCH_FORBIDDEN_LOOP",
                detail=CHILD_DISPATCH_FORBIDDEN_MESSAGE,
                run_steps=run_steps,
                repeat_count=rejection_count,
            )
            return paused, new_parent
        return None, new_parent
