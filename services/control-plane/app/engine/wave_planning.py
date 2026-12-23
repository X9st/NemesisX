"""Multi-wave planning helpers: wave summaries, convergence guards and review context."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CheckpointNodeType, FindingStatus
from app.domain.models.asset import Asset
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.domain.models.finding import Finding
from app.engine.state import MAX_WORKING_MEMORY_CHARS, CheckpointStateSnapshot

NO_OUTPUT_WAVE_LIMIT = 2

_BRANCH_STATUS_LABEL: dict[str, str] = {
    "PENDING": "待探索",
    "RUNNING": "运行中",
    "COMPLETED": "已完成",
    "FAILED": "失败",
    "PAUSED": "已暂停",
    "CANCELLED": "已取消",
    "SKIPPED": "已跳过",
}


@dataclass(slots=True)
class WaveSummary:
    """Aggregated results of one completed wave of Workers."""

    wave: int
    branches: list[dict[str, Any]] = field(default_factory=list)
    new_clues: list[dict[str, str]] = field(default_factory=list)
    new_endpoints: list[str] = field(default_factory=list)
    new_auth_keys: list[str] = field(default_factory=list)
    new_findings: list[dict[str, Any]] = field(default_factory=list)

    @property
    def has_output(self) -> bool:
        return bool(
            self.new_clues
            or self.new_endpoints
            or self.new_auth_keys
            or self.new_findings
        )

    def stats(self) -> dict[str, Any]:
        confirmed = sum(1 for item in self.new_findings if not item.get("suspected"))
        suspected = sum(1 for item in self.new_findings if item.get("suspected"))
        return {
            "branch_count": len(self.branches),
            "new_clue_count": len(self.new_clues),
            "new_endpoint_count": len(self.new_endpoints),
            "new_auth_key_count": len(self.new_auth_keys),
            "new_finding_count": len(self.new_findings),
            "confirmed_finding_count": confirmed,
            "suspected_finding_count": suspected,
            "has_output": self.has_output,
        }


def _snapshot_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _clue_pairs(snapshot: dict[str, Any]) -> list[tuple[str, str]]:
    raw = snapshot.get("discovered_clues")
    if not isinstance(raw, list):
        return []
    pairs: list[tuple[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip()
        value = str(item.get("value") or "").strip()
        if kind and value:
            pairs.append((kind, value))
    return pairs


def _str_values(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def _auth_keys(value: Any) -> list[str]:
    return sorted(str(key) for key in value) if isinstance(value, dict) else []


async def _endpoint_labels(session: AsyncSession, raw_ids: list[str]) -> list[str]:
    parsed: list[tuple[str, uuid.UUID]] = []
    for raw in raw_ids:
        try:
            parsed.append((raw, uuid.UUID(raw)))
        except ValueError:
            continue
    if not parsed:
        return raw_ids[:20]
    rows = (
        await session.execute(
            select(Asset.id, Asset.identifier).where(Asset.id.in_([item[1] for item in parsed]))
        )
    ).all()
    mapping = {str(asset_id): str(identifier) for asset_id, identifier in rows}
    return [mapping.get(raw, raw) for raw in raw_ids][:20]


async def summarize_wave(
    session: AsyncSession, engagement: Engagement, wave: int
) -> WaveSummary:
    """Collect branch conclusions plus new clues/endpoints/credentials/findings."""
    branches = list(
        (
            await session.execute(
                select(ExplorationBranch)
                .where(
                    ExplorationBranch.engagement_id == engagement.id,
                    ExplorationBranch.wave == wave,
                )
                .order_by(
                    ExplorationBranch.priority.asc(),
                    ExplorationBranch.created_at.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    summary = WaveSummary(wave=wave)
    seen_clues: set[tuple[str, str]] = set()
    seen_endpoints: set[str] = set()
    seen_auth: set[str] = set()
    earliest: datetime | None = None
    for branch in branches:
        if earliest is None or branch.created_at < earliest:
            earliest = branch.created_at
        root_node = (
            await session.get(CheckpointNode, branch.root_checkpoint_id)
            if branch.root_checkpoint_id is not None
            else None
        )
        root = _snapshot_dict(root_node.state_snapshot if root_node is not None else None)
        latest_node = await session.scalar(
            select(CheckpointNode)
            .where(
                CheckpointNode.engagement_id == engagement.id,
                CheckpointNode.branch_name == branch.branch_name,
            )
            .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
            .limit(1)
        )
        latest = _snapshot_dict(latest_node.state_snapshot if latest_node is not None else None)
        root_clues = set(_clue_pairs(root))
        for pair in _clue_pairs(latest):
            if pair in root_clues or pair in seen_clues:
                continue
            seen_clues.add(pair)
            summary.new_clues.append({"kind": pair[0], "value": pair[1]})
        root_endpoints = set(_str_values(root.get("discovered_endpoint_ids")))
        for endpoint_id in _str_values(latest.get("discovered_endpoint_ids")):
            if endpoint_id in root_endpoints or endpoint_id in seen_endpoints:
                continue
            seen_endpoints.add(endpoint_id)
            summary.new_endpoints.append(endpoint_id)
        root_auth = set(_auth_keys(root.get("auth_context")))
        for key in _auth_keys(latest.get("auth_context")):
            if key in root_auth or key in seen_auth:
                continue
            seen_auth.add(key)
            summary.new_auth_keys.append(key)
        payload = _snapshot_dict(latest_node.payload if latest_node is not None else None)
        raw_steps = latest.get("step_count", 0)
        try:
            steps = int(raw_steps or 0)
        except (TypeError, ValueError):
            steps = 0
        summary.branches.append(
            {
                "branch_name": branch.branch_name,
                "title": branch.title,
                "objective": branch.objective,
                "status": branch.status.value,
                "status_label": _BRANCH_STATUS_LABEL.get(
                    branch.status.value, branch.status.value
                ),
                "summary": str(
                    branch.summary or payload.get("summary") or payload.get("feedback") or ""
                )[:1000],
                "steps": steps,
            }
        )
    if branches and earliest is not None:
        findings = list(
            (
                await session.execute(
                    select(Finding)
                    .where(
                        Finding.engagement_id == engagement.id,
                        Finding.deleted_at.is_(None),
                        Finding.created_at >= earliest,
                    )
                    .order_by(Finding.created_at.asc(), Finding.id.asc())
                )
            )
            .scalars()
            .all()
        )
        for finding in findings:
            summary.new_findings.append(
                {
                    "id": str(finding.id),
                    "title": finding.title,
                    "severity": finding.severity.value,
                    "status": finding.status.value,
                    "suspected": finding.status is not FindingStatus.CONFIRMED,
                }
            )
    summary.new_endpoints = await _endpoint_labels(session, summary.new_endpoints)
    return summary


async def list_explored_directions(
    session: AsyncSession, engagement_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = (
        (
            await session.execute(
                select(ExplorationBranch)
                .where(ExplorationBranch.engagement_id == engagement_id)
                .order_by(
                    ExplorationBranch.wave.asc(),
                    ExplorationBranch.priority.asc(),
                    ExplorationBranch.created_at.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "wave": row.wave,
            "title": row.title,
            "objective": row.objective,
            "status": row.status.value,
            "status_label": _BRANCH_STATUS_LABEL.get(row.status.value, row.status.value),
            "summary": (row.summary or "")[:400],
        }
        for row in rows
    ]


async def trailing_idle_waves(session: AsyncSession, engagement_id: uuid.UUID) -> int:
    """Count consecutive reviewed waves that produced no findings/clues/assets/credentials."""
    nodes = (
        (
            await session.execute(
                select(CheckpointNode)
                .where(
                    CheckpointNode.engagement_id == engagement_id,
                    CheckpointNode.branch_name == "main",
                    CheckpointNode.node_type == CheckpointNodeType.PLAN,
                )
                .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
            )
        )
        .scalars()
        .all()
    )
    streak = 0
    for node in reversed(nodes):
        payload = _snapshot_dict(node.payload)
        if payload.get("wave_review") is not True:
            continue
        stats = payload.get("wave_stats")
        if not isinstance(stats, dict):
            continue
        if stats.get("has_output") is True:
            break
        streak += 1
    return streak


async def load_main_snapshot(
    session: AsyncSession, engagement_id: uuid.UUID
) -> CheckpointStateSnapshot:
    latest = await session.scalar(
        select(CheckpointNode)
        .where(
            CheckpointNode.engagement_id == engagement_id,
            CheckpointNode.branch_name == "main",
        )
        .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
        .limit(1)
    )
    if latest is None:
        return CheckpointStateSnapshot()
    try:
        return CheckpointStateSnapshot.model_validate(latest.state_snapshot or {})
    except ValueError:
        return CheckpointStateSnapshot()


def build_review_snapshot(
    base: CheckpointStateSnapshot,
    summary: WaveSummary,
    context: str,
) -> CheckpointStateSnapshot:
    snapshot = base.model_copy(deep=True)
    merged = [dict(item) for item in snapshot.discovered_clues if isinstance(item, dict)]
    seen = {(str(item.get("kind")), str(item.get("value"))) for item in merged}
    for clue in summary.new_clues:
        key = (clue["kind"], clue["value"])
        if key in seen:
            continue
        seen.add(key)
        merged.append({"kind": clue["kind"], "value": clue["value"]})
    snapshot.discovered_clues = merged[-120:]
    snapshot.working_memory_summary = context[:MAX_WORKING_MEMORY_CHARS]
    return snapshot


def snapshot_clue_preview(
    snapshot: CheckpointStateSnapshot, limit: int = 20
) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for clue in snapshot.discovered_clues:
        if not isinstance(clue, dict):
            continue
        kind = str(clue.get("kind") or "")
        value = str(clue.get("value") or "")
        if not kind or not value or (kind, value) in seen:
            continue
        seen.add((kind, value))
        result.append({"kind": kind, "value": value})
        if len(result) >= limit:
            break
    return result


def _truncate(text: str, limit: int) -> str:
    cleaned = " ".join(str(text or "").split())
    return cleaned if len(cleaned) <= limit else f"{cleaned[: limit - 1]}…"


def build_wave_review_context(
    summary: WaveSummary,
    directions: list[dict[str, Any]],
    *,
    idle_streak: int,
    saturated: bool,
    revisions: list[dict[str, Any]] | None = None,
) -> str:
    """Compose the Chinese wave-review briefing for the planner round."""
    lines = [
        (
            f"【波次复盘输入】第 {summary.wave} 波 Workers 已全部结束，"
            f"请执行第 {summary.wave + 1} 轮复盘规划。"
        ),
        "",
    ]
    if revisions:
        lines.append(
            "【最高优先级：规划修订】用户最近修改了任务目标或操作约束，"
            "本轮复盘规划必须先读取最新 structured_goals / structured_constraints，"
            "并优先围绕以下修订重新研判与派发："
        )
        for item in revisions[-10:]:
            raw_summary = item.get("summary") or item.get("revision_type") or "修订"
            lines.append(f"- {_truncate(str(raw_summary), 300)}")
        lines.append("")
    lines.append(f"本波分支结论（{len(summary.branches)} 个）：")
    if summary.branches:
        for item in summary.branches:
            conclusion = _truncate(str(item.get("summary") or ""), 360) or "无阶段结论"
            objective = _truncate(str(item.get("objective") or ""), 160)
            lines.append(
                f"- [{item.get('status_label')}] {item.get('title')}：{conclusion}"
                f"（目标：{objective}）"
            )
    else:
        lines.append("- 本波无分支记录。")
    lines.append("")
    if summary.new_clues:
        clues_text = "；".join(
            f"{item['kind']}:{item['value']}" for item in summary.new_clues[:24]
        )
        lines.append(f"本轮新增线索（{len(summary.new_clues)}）：{clues_text}")
    else:
        lines.append("本轮新增线索（0）：无")
    lines.append(
        f"本轮新增资产/接口（{len(summary.new_endpoints)}）："
        + ("、".join(summary.new_endpoints[:20]) if summary.new_endpoints else "无")
    )
    lines.append(
        f"本轮新增凭证字段（{len(summary.new_auth_keys)}）："
        + ("、".join(summary.new_auth_keys[:20]) if summary.new_auth_keys else "无")
    )
    if summary.new_findings:
        findings_text = "；".join(
            f"[{'疑似' if item.get('suspected') else '确认'}] {item.get('title')}"
            f"（{item.get('severity')}）"
            for item in summary.new_findings[:20]
        )
        lines.append(f"本轮新增漏洞（{len(summary.new_findings)}）：{findings_text}")
    else:
        lines.append("本轮新增漏洞（0）：无")
    lines.append("")
    lines.append(f"历史已探索方向清单（共 {len(directions)} 个，去重依据，禁止重复派发）：")
    if directions:
        for item in directions[:60]:
            summary_text = _truncate(str(item.get("summary") or ""), 120) or "—"
            lines.append(
                f"- [第{int(item.get('wave') or 1)}波][{item.get('status_label')}] "
                f"{item.get('title')}（目标：{_truncate(str(item.get('objective') or ''), 100)}）"
                f" 结论：{summary_text}"
            )
    else:
        lines.append("- 无历史方向。")
    lines.append("")
    if saturated:
        lines.append(
            f"【自动止损】已连续 {idle_streak} 个波次无新增漏洞、线索、资产或凭证，"
            "攻击面判定已饱和；本轮必须 finalize 输出明确收敛依据与全局总结，编排器将强制收敛。"
        )
    else:
        lines.append(f"当前连续无产出波次：{idle_streak}/{NO_OUTPUT_WAVE_LIMIT}。")
    lines.extend(
        [
            "决策要求（只能二选一）：",
            "- dispatch：仅针对本轮新暴露的高价值线索或可串联漏洞链派发下一波 Workers；"
            "所有方向必须经过跨波次全局语义去重。",
            "- finalize：当目标攻击面已充分覆盖或无新增高价值方向时，输出明确收敛依据与全局总结。",
        ]
    )
    return "\n".join(lines)


def convergence_summary_text(
    summary: WaveSummary, reason: str, planner_summary: str
) -> str:
    del summary
    base = planner_summary.strip()
    if base:
        return base
    if reason == "NO_OUTPUT_SATURATION":
        return (
            f"连续 {NO_OUTPUT_WAVE_LIMIT} 个波次无新增漏洞、线索、资产或凭证，"
            "攻击面已饱和，任务自动收敛。"
        )
    if reason == "DUPLICATE_DIRECTIONS":
        return (
            "本轮复盘规划派发的方向全部与历史探索语义重复，无新增高价值方向，"
            "攻击面已收敛。"
        )
    if reason == "BRANCH_LIMIT":
        return "已达到任务级探索分支上限，无新增可用方向，任务收敛。"
    if reason == "EMPTY_DISPATCH":
        return "本轮复盘规划未产出有效新方向，任务收敛。"
    if reason == "TOKEN_BUDGET_EXCEEDED":
        return "任务已达全局 Token 预算上限，已停止派发新波次并优雅收敛。"
    if reason == "MAX_STEPS_EXCEEDED":
        return "任务已达全局步数上限，已停止派发新波次并优雅收敛。"
    return "规划引擎判定目标攻击面已充分覆盖、无新增高价值方向，任务收敛。"
