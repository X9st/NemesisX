"""Planner-dispatched exploration branches: derivation, queue and status helpers."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import CheckpointNodeType, ExplorationBranchSource, ExplorationBranchStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.exploration import ExplorationBranch
from app.engine.state import CheckpointStateSnapshot

MAX_BRANCHES_DEFAULT = 0
MAX_BRANCH_MEMORY_CHARS = 3000

CHILD_DISPATCH_FORBIDDEN_MESSAGE = (
    "当前为子探索分支，禁止继续派发子方向，请直接调用工具验证本分支目标"
    "（新发现的高价值端点请写入线索/资产，不要另起分支）。"
)
BRANCH_LIMIT_FEEDBACK = (
    "已达到任务级探索分支上限（max_branches={limit}），禁止继续派发新方向，"
    "请基于已有探索分支完成评估并结束。"
)
BRANCH_DUPLICATE_FEEDBACK = (
    "待派发的探索方向与已有分支语义重复（如重复的 WebSocket / 前端 JS / "
    "后台接口方向），已拒绝重复派发，请聚焦已有分支目标。"
)
CHILD_ZERO_TOOL_FEEDBACK = (
    "[系统自检] 当前子探索分支尚未执行任何实质工具调用，禁止空交卷；请先执行本分支核心探测。"
    "若确实无可用工具或受阻（如需要登录凭证），请在 finalize 载荷中提供 blocked_reason "
    "明确说明阻塞原因后再结束。"
)
BRANCH_STALLED_REASON = "连续出现重复请求或同类工具报错且无新线索，已自动暂停该分支"
DUPLICATE_HINT_FALLBACK = "请直接查看资产表或对应分支的检查点复用已有线索"

_STOP_MODIFIERS = (
    "深入",
    "全面",
    "系统化",
    "详细",
    "进一步",
    "安全测试",
    "安全排查",
    "安全评估",
    "测试",
    "探测",
    "排查",
    "分析",
    "提取",
    "验证",
    "梳理",
    "检查",
    "抓取",
    "获取",
    "枚举",
    "清单",
    "基线",
    "匿名",
    "差异",
    "差分",
    "接口",
    "方向",
    "路径",
    "链路",
    "线索",
    "风险",
    "当前",
    "主要",
    "核心",
)
_WS_RE = re.compile(r"websocket|wss?://|(^|[^a-z])ws([^a-z]|$)", re.IGNORECASE)
_JS_RE = re.compile(
    r"\.js\b|js\s*bundle|bundle|chunk|主包|脚本|前端\s*js|路由提取|接口清单|请求封装|"
    r"硬编码密钥|密钥与内部",
    re.IGNORECASE,
)
_LOGIN_RE = re.compile(r"登录|login|sso|验证码|认证链路|账号|会话", re.IGNORECASE)
_ADMIN_RE = re.compile(
    r"后台接口|后台网关|后台管理|后台鉴权|管理后台|/admin\b|未授权接口|匿名可达|鉴权基线|鉴权排查",
    re.IGNORECASE,
)
_STATIC_RE = re.compile(r"sourcemap|source\s*map|敏感端点|静态资源|泄露|\.git|备份", re.IGNORECASE)
_FILE_RE = re.compile(r"上传|下载|导出|文件", re.IGNORECASE)
_TOPIC_BUCKETS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("websocket", _WS_RE),
    ("frontend_js", _JS_RE),
    ("login_auth", _LOGIN_RE),
    ("admin_api", _ADMIN_RE),
    ("static_leak", _STATIC_RE),
    ("file_flow", _FILE_RE),
)


@dataclass(slots=True)
class BranchSpec:
    title: str
    objective: str
    priority: int = 100
    branch_name: str = ""


@dataclass(slots=True)
class CreatedBranch:
    branch: ExplorationBranch
    checkpoint: CheckpointNode


def _unique(values: list[str], limit: int = 8) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        value = str(raw).strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
        if len(result) >= limit:
            break
    return result


def _clue_values(snapshot: CheckpointStateSnapshot, kinds: set[str]) -> list[str]:
    return _unique(
        [
            str(clue.get("value") or "").strip()
            for clue in (snapshot.discovered_clues or [])
            if isinstance(clue, dict) and str(clue.get("kind") or "") in kinds
        ],
        10,
    )


def _api_base_label(value: str) -> str:
    raw = value.strip()
    if not raw:
        return ""
    if raw.startswith(("http://", "https://")):
        parts = urlsplit(raw)
        path = parts.path.rstrip("/")
        if path:
            return path
        return parts.hostname or raw
    return raw.rstrip("/")


def derive_branch_specs(
    snapshot: CheckpointStateSnapshot,
    *,
    websocket_tool_available: bool = False,
    has_auth_context: bool = False,
) -> list[BranchSpec]:
    """Derive focused Chinese-titled exploration directions from recon clues."""
    scripts = _clue_values(snapshot, {"js"})
    api_bases = _clue_values(snapshot, {"api_base"})
    sockets = _clue_values(snapshot, {"socket"})
    forms = _clue_values(snapshot, {"form"})
    paths = _clue_values(snapshot, {"path"})
    login_paths = [path for path in paths if "login" in path.lower() or "auth" in path.lower()]

    specs: list[BranchSpec] = []
    if scripts:
        title = "前端 JS 路由与接口提取"
        shown = ", ".join(scripts[:4])
        objective = (
            f"拉取并分析前端 JS 脚本（{shown}），提取全部 API 路由、鉴权方式与隐藏参数，"
            "并逐一探测验证，不要把首页静态壳当作结束依据"
        )
        specs.append(BranchSpec(title=title, objective=objective, priority=10))
    if api_bases:
        label = _api_base_label(api_bases[0]) or "后台接口"
        title = f"后台接口与鉴权排查（{label}）"
        objective = (
            f"围绕 {'、'.join(api_bases[:3])} 对应的后端接口开展未授权访问、登录鉴权、"
            "会话机制、越权（IDOR/BOLA）与注入类测试，并记录已验证与未验证接口"
        )
        specs.append(BranchSpec(title=title, objective=objective, priority=20))
    if sockets and (websocket_tool_available or has_auth_context):
        title = "WebSocket 接口安全测试"
        objective = (
            f"分析并测试 WebSocket 端点（{sockets[0]}）的握手鉴权、消息越权、"
            "输入校验与注入风险"
        )
        specs.append(BranchSpec(title=title, objective=objective, priority=30))
    if forms or login_paths:
        target = "、".join((forms or login_paths)[:3]) or "登录入口"
        title = "登录与认证流程测试"
        objective = (
            f"梳理 {target} 对应的登录/认证流程、账号体系、验证码、会话 Cookie 与认证绕过风险"
        )
        specs.append(BranchSpec(title=title, objective=objective, priority=40))
    return specs


def normalize_topic_text(title: str, objective: str = "") -> str:
    text = f"{title} {objective}".lower()
    for word in _STOP_MODIFIERS:
        text = text.replace(word, "")
    return re.sub(r"[\s，。；;、/|:：()（）\[\]【】\"'`~!?？.,_-]+", "", text)


def branch_topic_bucket(title: str, objective: str = "") -> str:
    text = f"{title} {objective}".lower()
    for bucket, pattern in _TOPIC_BUCKETS:
        if pattern.search(text):
            return f"bucket:{bucket}"
    normalized = normalize_topic_text(title, objective)
    return f"generic:{normalized[:120]}" if normalized else f"generic:{title.strip().lower()[:120]}"


def topics_are_duplicate(
    title: str,
    objective: str,
    existing_title: str,
    existing_objective: str = "",
) -> bool:
    key_a = branch_topic_bucket(title, objective)
    key_b = branch_topic_bucket(existing_title, existing_objective)
    if key_a.startswith("bucket:") or key_b.startswith("bucket:"):
        return key_a == key_b
    a = normalize_topic_text(title, objective)
    b = normalize_topic_text(existing_title, existing_objective)
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) >= 8 and (a in b or b in a):
        return True
    grams_a = {a[index : index + 2] for index in range(max(1, len(a) - 1))}
    grams_b = {b[index : index + 2] for index in range(max(1, len(b) - 1))}
    union = grams_a | grams_b
    return bool(union) and len(grams_a & grams_b) / len(union) >= 0.72


def select_relevant_clues(
    clues: list[dict[str, str]] | None,
    title: str,
    objective: str,
) -> list[dict[str, str]]:
    """Keep only clues relevant to this branch topic (bounded)."""
    items = [clue for clue in (clues or []) if isinstance(clue, dict)]
    if not items:
        return []
    bucket = branch_topic_bucket(title, objective).removeprefix("bucket:")
    kind_map: dict[str, set[str]] = {
        "websocket": {"socket"},
        "frontend_js": {"js", "api_path", "api_base"},
        "login_auth": {"form", "path", "api_base"},
        "admin_api": {"api_base", "api_path", "path"},
        "static_leak": {"path", "js"},
        "file_flow": {"path", "form"},
    }
    allowed = kind_map.get(bucket)
    selected: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for clue in items:
        kind = str(clue.get("kind") or "").strip()
        value = str(clue.get("value") or "").strip()
        if not kind or not value:
            continue
        if allowed is not None and kind not in allowed:
            continue
        key = (kind, value)
        if key in seen:
            continue
        seen.add(key)
        selected.append({"kind": kind, "value": value})
        if len(selected) >= 12:
            break
    return selected


MAX_BRANCH_RULES_CHARS = 1200


def build_child_snapshot(
    source: CheckpointStateSnapshot,
    title: str,
    objective: str,
    *,
    rules: str = "",
) -> CheckpointStateSnapshot:
    """Build an isolated compact snapshot for one exploration branch."""
    clues = select_relevant_clues(source.discovered_clues, title, objective)
    scope = "；".join(
        str(goal).strip() for goal in source.active_goals[:2] if str(goal).strip()
    )[:500]
    lines: list[str] = []
    if scope:
        lines.append(f"目标范围：{scope}")
    lines.append(f"[探索方向] {title}：{objective}")
    cleaned_rules = rules.strip()
    if cleaned_rules:
        rule_line = f"任务规则：{cleaned_rules[:MAX_BRANCH_RULES_CHARS]}"
        if len(cleaned_rules) > MAX_BRANCH_RULES_CHARS:
            rule_line += "…"
        lines.append(rule_line)
    if clues:
        summary = "；".join(
            f"{clue.get('kind')}:{clue.get('value')}" for clue in clues[:8]
        )
        lines.append(f"相关线索：{summary[:1200]}")
    memory = "\n".join(lines)[:MAX_BRANCH_MEMORY_CHARS]
    return CheckpointStateSnapshot(
        schema_version=source.schema_version,
        active_goals=[objective],
        auth_context=dict(source.auth_context),
        working_memory_summary=memory,
        discovered_endpoint_ids=list(source.discovered_endpoint_ids[-20:]),
        attempted_action_hashes=list(source.attempted_action_hashes[-60:]),
        attempted_request_keys=list(source.attempted_request_keys[-60:]),
        discovered_clues=clues,
        session_state=source.session_state.model_copy(deep=True),
        step_count=0,
        branch_token_usage=source.branch_token_usage,
        branch_input_tokens=source.branch_input_tokens,
        branch_cached_tokens=source.branch_cached_tokens,
        branch_output_tokens=source.branch_output_tokens,
    )


def effective_max_branches(
    engagement: Engagement | None, default: int = MAX_BRANCHES_DEFAULT
) -> int:
    """Return the task-level branch cap; ``0`` means unlimited."""
    safety: dict[str, Any] = {}
    if engagement is not None and isinstance(engagement.safety_policy, dict):
        safety = engagement.safety_policy
    raw = safety.get("max_branches", default)
    parsed = default
    if isinstance(raw, (int, float, str)) and not isinstance(raw, bool):
        try:
            parsed = int(raw)
        except ValueError:
            parsed = default
    return max(0, parsed)


def has_websocket_tool(tools: list[Any]) -> bool:
    pattern = re.compile(r"(^|[._-])ws([._-]|$)|websocket", re.IGNORECASE)
    for tool in tools:
        name = str(getattr(tool, "name", tool) or "")
        description = str(getattr(tool, "description", "") or "")
        if pattern.search(name) or "websocket" in description.lower():
            return True
    return False


async def prepare_branch_specs(
    session: AsyncSession,
    *,
    engagement: Engagement,
    specs: list[BranchSpec],
    max_branches: int,
) -> tuple[list[BranchSpec], str | None]:
    """Apply semantic dedupe and the task-level branch cap before dispatch."""
    existing_rows = (
        await session.execute(
            select(ExplorationBranch.title, ExplorationBranch.objective).where(
                ExplorationBranch.engagement_id == engagement.id
            )
        )
    ).all()
    existing: list[tuple[str, str]] = [
        (str(title or ""), str(objective or "")) for title, objective in existing_rows
    ]
    if max_branches > 0 and len(existing) >= max_branches:
        return [], BRANCH_LIMIT_FEEDBACK.format(limit=max_branches)
    unique: list[BranchSpec] = []
    seen = list(existing)
    for spec in specs:
        title = " ".join(str(spec.title).split())[:120]
        if not title:
            continue
        objective = " ".join(str(spec.objective or title).split())[:2000]
        if any(
            topics_are_duplicate(title, objective, existing_title, existing_objective)
            for existing_title, existing_objective in seen
        ):
            continue
        seen.append((title, objective))
        unique.append(BranchSpec(title=title, objective=objective, priority=spec.priority))
    if not unique:
        return [], BRANCH_DUPLICATE_FEEDBACK
    if max_branches > 0 and len(existing) + len(unique) > max_branches:
        return [], BRANCH_LIMIT_FEEDBACK.format(limit=max_branches)
    return unique, None


def assign_branch_names(specs: list[BranchSpec], *, prefix: str = "auto") -> list[BranchSpec]:
    """Pre-assign branch names so dispatch payloads can link to them."""
    for spec in specs:
        if not spec.branch_name:
            spec.branch_name = f"{prefix}-{uuid.uuid4().hex[:8]}"
    return specs


def parse_dispatch_specs(raw: Any) -> list[BranchSpec]:
    """Validate planner-supplied branch specs for the ``dispatch`` action."""
    if not isinstance(raw, list):
        return []
    specs: list[BranchSpec] = []
    seen_titles: set[str] = set()
    for index, item in enumerate(raw[:12]):
        if not isinstance(item, dict):
            continue
        title = " ".join(str(item.get("title") or "").split())[:120]
        if not title or title in seen_titles:
            continue
        objective = " ".join(
            str(item.get("objective") or item.get("task") or title).split()
        )[:2000]
        raw_priority = item.get("priority")
        priority = 10 + index * 10
        if isinstance(raw_priority, int) and not isinstance(raw_priority, bool):
            priority = raw_priority
        seen_titles.add(title)
        specs.append(BranchSpec(title=title, objective=objective, priority=priority))
    return specs


def human_branch_title(instruction: str) -> str:
    first_line = next(
        (line.strip() for line in (instruction or "").splitlines() if line.strip()), ""
    )
    title = first_line or "人工指令探索"
    if len(title) > 44:
        title = title[:43].rstrip() + "…"
    return title


async def create_exploration_branches(
    session: AsyncSession,
    *,
    engagement: Engagement,
    source_snapshot: CheckpointStateSnapshot,
    parent_checkpoint_id: uuid.UUID | None,
    specs: list[BranchSpec],
    source: ExplorationBranchSource = ExplorationBranchSource.AUTO,
    wave: int = 1,
    rules_text: str | None = None,
) -> list[CreatedBranch]:
    """Persist exploration branch rows and their root checkpoints."""
    created: list[CreatedBranch] = []
    prefix = "auto" if source is ExplorationBranchSource.AUTO else "branch"
    source_rules = (
        rules_text
        if rules_text is not None
        else str((engagement.safety_policy or {}).get("note") or "")
    )
    rules = source_rules.strip()[:4000]
    seen: set[str] = set()
    for spec in specs:
        title = " ".join(str(spec.title).split())[:120]
        if not title or title in seen:
            continue
        seen.add(title)
        objective = " ".join(str(spec.objective or title).split())[:2000]
        branch_name = spec.branch_name or f"{prefix}-{uuid.uuid4().hex[:8]}"
        branch_snapshot = build_child_snapshot(
            source_snapshot, title, objective, rules=rules
        )
        checkpoint = CheckpointNode(
            engagement_id=engagement.id,
            parent_id=parent_checkpoint_id,
            branch_name=branch_name,
            node_type=CheckpointNodeType.PLAN,
            state_snapshot=branch_snapshot.model_dump(mode="json"),
            payload={
                "root": True,
                "auto_branch": True,
                "branch_title": title,
                "branch_source": source.value,
                "objective": objective,
                "wave": wave,
            },
        )
        session.add(checkpoint)
        await session.flush()
        branch = ExplorationBranch(
            engagement_id=engagement.id,
            branch_name=branch_name,
            title=title,
            objective=objective,
            source=source,
            status=ExplorationBranchStatus.PENDING,
            priority=max(0, int(spec.priority)),
            root_checkpoint_id=checkpoint.id,
            wave=max(1, int(wave)),
        )
        session.add(branch)
        await session.flush()
        created.append(CreatedBranch(branch=branch, checkpoint=checkpoint))
    return created


async def register_human_branch(
    session: AsyncSession,
    *,
    engagement_id: uuid.UUID,
    branch_name: str,
    instruction: str,
) -> ExplorationBranch | None:
    """Track a human-instructed branch so the outline can show its Chinese title."""
    if not branch_name or branch_name == "main":
        return None
    existing = await session.scalar(
        select(ExplorationBranch).where(
            ExplorationBranch.engagement_id == engagement_id,
            ExplorationBranch.branch_name == branch_name,
        )
    )
    if existing is not None:
        return existing
    branch = ExplorationBranch(
        engagement_id=engagement_id,
        branch_name=branch_name,
        title=human_branch_title(instruction),
        objective=instruction.strip()[:2000],
        source=ExplorationBranchSource.HUMAN,
        status=ExplorationBranchStatus.RUNNING,
        priority=0,
    )
    session.add(branch)
    await session.flush()
    return branch


async def count_auto_branches(session: AsyncSession, engagement_id: uuid.UUID) -> int:
    total = await session.scalar(
        select(func.count())
        .select_from(ExplorationBranch)
        .where(
            ExplorationBranch.engagement_id == engagement_id,
            ExplorationBranch.source == ExplorationBranchSource.AUTO,
        )
    )
    return int(total or 0)


async def has_unfinished_branches(session: AsyncSession, engagement_id: uuid.UUID) -> bool:
    row = await session.scalar(
        select(ExplorationBranch.id)
        .where(
            ExplorationBranch.engagement_id == engagement_id,
            ExplorationBranch.status.in_(
                [ExplorationBranchStatus.PENDING, ExplorationBranchStatus.RUNNING]
            ),
        )
        .limit(1)
    )
    return row is not None


async def mark_branch_status(
    session: AsyncSession,
    *,
    engagement_id: uuid.UUID,
    branch_name: str,
    status: ExplorationBranchStatus,
    summary: str | None = None,
) -> None:
    row = await session.scalar(
        select(ExplorationBranch).where(
            ExplorationBranch.engagement_id == engagement_id,
            ExplorationBranch.branch_name == branch_name,
        )
    )
    if row is None:
        return
    row.status = status
    if summary is not None:
        row.summary = summary[:2000]
    await session.flush()


async def cancel_pending_branches(
    session: AsyncSession,
    engagement_id: uuid.UUID,
    *,
    reason: str,
) -> int:
    """Atomically cancel every PENDING exploration branch of an engagement."""
    result = await session.execute(
        update(ExplorationBranch)
        .where(
            ExplorationBranch.engagement_id == engagement_id,
            ExplorationBranch.status == ExplorationBranchStatus.PENDING,
        )
        .values(status=ExplorationBranchStatus.CANCELLED, summary=reason[:2000])
    )
    return int(getattr(result, "rowcount", 0) or 0)
