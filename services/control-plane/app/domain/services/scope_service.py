"""Automatic engagement scope rules derived from the task target description."""

from __future__ import annotations

import ipaddress
import re
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    AssetSource,
    AssetType,
    ConstraintEffect,
    ScopeMatchType,
    ScopeRuleEffect,
    ScopeRuleSource,
)
from app.domain.models.asset import Asset, ScopeRule
from app.domain.models.engagement import Engagement
from app.domain.models.planning import EngagementConstraint
from app.domain.services.finding_service import upsert_asset

_URL_RE = re.compile(r"https?://[^\s<>\"'，。；;）)\]]+", re.IGNORECASE)
_DOMAIN_RE = re.compile(
    r"(?<![@\w.-])((?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,24})(?![\w.-])"
)
_IPV4_RE = re.compile(r"(?<![\d.])((?:\d{1,3}\.){3}\d{1,3})(?![\d.])")
_CLAUSE_SPLIT_RE = re.compile(r"[。；;！!？?\n，,但]")
_NEGATION_RE = re.compile(
    "|".join(
        re.escape(token)
        for token in sorted(
            (
                "不允许",
                "不可",
                "不得",
                "不要",
                "不能",
                "除外",
                "排除",
                "禁止",
                "严禁",
                "不包括",
                "不含",
                "勿",
                "forbid",
                "exclude",
                "except",
                "deny",
                "do not",
                "don't",
                "never",
            ),
            key=len,
            reverse=True,
        )
    ),
    re.IGNORECASE,
)
_POSITIVE_RE = re.compile(
    "|".join(
        re.escape(token)
        for token in (
            "允许",
            "授权",
            "包括",
            "包含",
            "放行",
            "白名单",
            "allow",
            "include",
            "whitelist",
        )
    ),
    re.IGNORECASE,
)
_SUFFIX_NEGATION_RE = re.compile(r"^\s*(?:除外|排除|禁止|不要|不得|不允许)")
_DOMAIN_WILDCARD_RE = re.compile(
    r"(?:\*\.)?(?:[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)|\*"
)
_PORT_RANGE_RE = re.compile(r"^\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*$")
_FILE_TLDS = frozenset(
    {
        "js", "mjs", "css", "png", "jpg", "jpeg", "gif", "svg", "ico", "webp",
        "woff", "woff2", "ttf", "eot", "map", "html", "htm", "php", "asp",
        "aspx", "jsp", "json", "xml", "txt", "pdf", "zip", "rar", "mp4", "mp3",
    }
)
_CONSTRAINT_HOST_RE = re.compile(
    r"(?<![@\w.-])((?:\*\.|\.)?(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,24})(?![\w.-])"
)
_AUTO_EXPAND_HINT_RE = re.compile(
    r"\bfofa\b|测绘|子域名|资产发现|资产测绘|全量站点|所有站点|所有院校|厂商|关键字|搜索语法",
    re.IGNORECASE,
)
_SEMANTIC_BLOCK_RULES: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (
        re.compile(r"医院|医疗|hospital", re.IGNORECASE),
        re.compile(r"(^|[.-])(hospital|hosp|yiyuan|medical|med|yy)([.-]|$)", re.IGNORECASE),
    ),
    (
        re.compile(r"企业|公司|company|corp|enterprise", re.IGNORECASE),
        re.compile(
            r"(^|[.-])(company|corp|corporation|enterprise|qiye|group|biz)([.-]|$)",
            re.IGNORECASE,
        ),
    ),
    (
        re.compile(r"政府|政务|gov", re.IGNORECASE),
        re.compile(r"(^|[.-])gov([.-]|$)|\.gov\.cn$", re.IGNORECASE),
    ),
)


@dataclass(slots=True)
class AutoExpandResult:
    enabled: bool = False
    added_hosts: list[str] = field(default_factory=list)
    added_rules: list[ScopeRule] = field(default_factory=list)
    added_asset_ids: list[uuid.UUID] = field(default_factory=list)
    blocked: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ScopeRuleSpec:
    effect: ScopeRuleEffect
    match_type: ScopeMatchType
    pattern: str
    priority: int


def _extract_host_matches(text: str | None) -> list[tuple[str, int, int]]:
    if not text:
        return []
    matches: list[tuple[str, int, int]] = []
    seen_spans: set[tuple[int, int]] = set()
    for match in _URL_RE.finditer(text):
        raw = match.group(0).rstrip(".,;:!?)）】")
        try:
            parsed = urlsplit(raw)
        except ValueError:
            continue
        if parsed.hostname:
            matches.append((parsed.hostname.strip().strip(".").lower(), *match.span()))
            seen_spans.add(match.span())
    for match in _IPV4_RE.finditer(text):
        if any(start <= match.start() < end for start, end in seen_spans):
            continue
        try:
            ipaddress.ip_address(match.group(1))
        except ValueError:
            continue
        matches.append((match.group(1), *match.span()))
    for match in _DOMAIN_RE.finditer(text):
        if any(start <= match.start() < end for start, end in seen_spans):
            continue
        host = match.group(1).strip(".").lower()
        if host:
            matches.append((host, *match.span()))
    matches.sort(key=lambda item: item[1])
    return matches


def _negated_in_clause(clause: str, start: int, end: int) -> bool:
    prefix = clause[:start]
    negations = list(_NEGATION_RE.finditer(prefix))
    if negations:
        last_negation = negations[-1]
        if not _POSITIVE_RE.search(prefix[last_negation.end() :]):
            return True
    suffix = clause[end : end + 12]
    return bool(_SUFFIX_NEGATION_RE.match(suffix))


def derive_scope_rules(text: str | None) -> list[ScopeRuleSpec]:
    """Derive ALLOW scope rules from positive host mentions only.

    Domains/IPs in negated context (禁止/不要/排除/除外 etc.) are never turned
    into ALLOW rules.
    """
    if not text:
        return []
    specs: list[ScopeRuleSpec] = []
    seen: set[tuple[ScopeMatchType, str]] = set()

    def push(
        effect: ScopeRuleEffect, match_type: ScopeMatchType, pattern: str, priority: int
    ) -> None:
        key = (match_type, pattern)
        if key in seen:
            return
        seen.add(key)
        specs.append(ScopeRuleSpec(effect, match_type, pattern, priority))

    for clause in _CLAUSE_SPLIT_RE.split(text):
        if not clause.strip():
            continue
        for host, start, end in _extract_host_matches(clause):
            if _negated_in_clause(clause, start, end):
                continue
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                ip = None
            if ip is not None:
                suffix = "/32" if ip.version == 4 else "/128"
                push(ScopeRuleEffect.ALLOW, ScopeMatchType.CIDR, f"{ip}{suffix}", 10)
                continue
            # Exact host plus one-or-more-subdomain wildcard (root and subdomains).
            push(ScopeRuleEffect.ALLOW, ScopeMatchType.DOMAIN_WILDCARD, host, 10)
            push(ScopeRuleEffect.ALLOW, ScopeMatchType.DOMAIN_WILDCARD, f"*.{host}", 5)
    return specs


def normalize_scope_rule(
    *,
    effect: ScopeRuleEffect,
    match_type: ScopeMatchType,
    pattern: str,
    priority: int = 10,
) -> ScopeRuleSpec:
    """Validate and normalize an operator-managed scope rule."""
    raw = " ".join(str(pattern or "").split()).strip()
    if not raw:
        raise ValueError("范围规则内容不能为空")
    if match_type is ScopeMatchType.DOMAIN_WILDCARD:
        value = raw.lower().rstrip(".")
        if "://" in value:
            try:
                value = (urlsplit(value).hostname or "").lower().rstrip(".")
            except ValueError as exc:
                raise ValueError("域名通配规则格式无效") from exc
        if value.startswith("."):
            value = f"*{value}"
        if not value or not _DOMAIN_WILDCARD_RE.fullmatch(value):
            raise ValueError("域名通配规则格式无效（示例：*.gov.cn 或 example.com）")
        return ScopeRuleSpec(effect, match_type, value, priority)
    if match_type is ScopeMatchType.CIDR:
        value = raw
        if "/" not in value:
            try:
                ip = ipaddress.ip_address(value)
            except ValueError as exc:
                raise ValueError("CIDR 规则格式无效（示例：10.0.0.0/8）") from exc
            value = f"{value}/{'32' if ip.version == 4 else '128'}"
        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError as exc:
            raise ValueError("CIDR 规则格式无效（示例：10.0.0.0/8）") from exc
        return ScopeRuleSpec(effect, match_type, str(network), priority)
    if match_type is ScopeMatchType.URL_REGEX:
        try:
            re.compile(raw)
        except re.error as exc:
            raise ValueError(f"URL 正则规则格式无效：{exc}") from exc
        return ScopeRuleSpec(effect, match_type, raw, priority)
    if match_type is ScopeMatchType.PORT_RANGE:
        if not _PORT_RANGE_RE.fullmatch(raw):
            raise ValueError("端口范围格式无效（示例：443,8443-8444）")
        return ScopeRuleSpec(effect, match_type, raw, priority)
    raise ValueError(f"不支持的匹配类型：{match_type}")


async def ensure_engagement_scope_rules(
    session: AsyncSession, engagement: Engagement
) -> list[ScopeRule]:
    """Ensure an engagement has scope rules; derive them from description once."""
    existing = list(
        (
            await session.execute(
                select(ScopeRule)
                .where(ScopeRule.engagement_id == engagement.id)
                .order_by(ScopeRule.priority.desc(), ScopeRule.id.asc())
            )
        )
        .scalars()
        .all()
    )
    if existing:
        if not engagement.scope_rules_initialized:
            engagement.scope_rules_initialized = True
        return existing
    if engagement.scope_rules_initialized:
        return []
    specs = derive_scope_rules(engagement.description)
    engagement.scope_rules_initialized = True
    if not specs:
        return []
    rows = [
        ScopeRule(
            engagement_id=engagement.id,
            rule_effect=spec.effect,
            match_type=spec.match_type,
            pattern=spec.pattern,
            priority=spec.priority,
            source=ScopeRuleSource.DERIVED,
        )
        for spec in specs
    ]
    session.add_all(rows)
    await session.flush()
    return rows


async def sync_engagement_policy_to_runners(engine: object, engagement_id: uuid.UUID) -> int:
    """Push updated scope/safety policy to every connected runner (best effort)."""
    hub = getattr(engine, "hub", None)
    gateway = getattr(engine, "gateway", None)
    sync_all = getattr(gateway, "sync_policy_to_all_runners", None)
    if callable(sync_all):
        try:
            return int(await sync_all(engagement_id=str(engagement_id)))
        except Exception:
            return 0
    sync = getattr(gateway, "sync_engagement_policy", None)
    if hub is None or not callable(sync):
        return 0
    try:
        runner_ids = list(hub.online_runners())
    except Exception:
        return 0
    pushed = 0
    for runner_id in runner_ids:
        try:
            await sync(engagement_id=str(engagement_id), runner_id=runner_id)
            pushed += 1
        except Exception:
            continue
    return pushed


def scope_rule_to_dict(rule: ScopeRule) -> dict[str, object]:
    return {
        "id": str(rule.id),
        "effect": rule.rule_effect.value,
        "match_type": rule.match_type.value,
        "pattern": rule.pattern,
        "priority": int(rule.priority or 0),
        "source": rule.source.value,
    }


def auto_expand_enabled(engagement: Engagement) -> bool:
    safety = engagement.safety_policy if isinstance(engagement.safety_policy, dict) else {}
    return safety.get("auto_expand_scope") is True


def infer_auto_expand_scope(description: str | None, note: str | None = None) -> bool:
    """Infer auto-expand for vendor/keyword mapping prompts without fixed hosts."""
    text = f"{description or ''}\n{note or ''}"
    if not _AUTO_EXPAND_HINT_RE.search(text):
        return False
    return not derive_scope_rules(description)


def extract_candidate_hosts(text: str | None, *, limit: int = 200) -> list[str]:
    """Best-effort host/IP extraction from tool stdout, JSON, HTML or headers."""
    if not text:
        return []
    result: list[str] = []
    seen: set[str] = set()
    for host, _start, _end in _extract_host_matches(text):
        cleaned = host.strip("[]").strip(".").lower()
        if not cleaned or len(cleaned) > 253 or cleaned in seen:
            continue
        try:
            ipaddress.ip_address(cleaned)
        except ValueError:
            tld = cleaned.rsplit(".", 1)[-1]
            if tld in _FILE_TLDS or ".." in cleaned or not re.fullmatch(r"[a-z0-9.-]+", cleaned):
                continue
            if cleaned == "localhost":
                continue
        seen.add(cleaned)
        result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def _normalize_candidate_host(raw: str) -> str:
    value = str(raw or "").strip().strip("[]").strip(".").lower()
    if "://" in value:
        try:
            value = (urlsplit(value).hostname or "").strip(".").lower()
        except ValueError:
            return ""
    if value.startswith("*."):
        value = value[2:]
    if not value or len(value) > 253 or " " in value or "/" in value:
        return ""
    try:
        ipaddress.ip_address(value)
    except ValueError:
        tld = value.rsplit(".", 1)[-1] if "." in value else ""
        if not tld or tld in _FILE_TLDS or not re.fullmatch(r"[a-z0-9.-]+", value):
            return ""
    return value


def _match_domain_pattern(pattern: str, host: str) -> bool:
    p = pattern.strip().lower().rstrip(".")
    h = host.strip().lower().rstrip(".")
    if not p or not h:
        return False
    if p == "*":
        return True
    if p.startswith("*."):
        suffix = p[1:]
        return len(h) > len(suffix) and h.endswith(suffix)
    if p.startswith("."):
        return len(h) > len(p) and h.endswith(p)
    return h == p


def _scope_rule_matches_host(rule: ScopeRule, host: str) -> bool:
    try:
        match_type = ScopeMatchType(rule.match_type)
    except ValueError:
        return False
    pattern = str(rule.pattern or "").strip()
    if match_type is ScopeMatchType.DOMAIN_WILDCARD:
        return _match_domain_pattern(pattern, host)
    if match_type is ScopeMatchType.CIDR:
        try:
            return ipaddress.ip_address(host) in ipaddress.ip_network(pattern, strict=False)
        except ValueError:
            return False
    if match_type is ScopeMatchType.URL_REGEX:
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error:
            return False
        return bool(
            regex.search(f"https://{host}/")
            or regex.search(f"http://{host}/")
            or regex.search(host)
        )
    return False


def constraint_blocks_host(content: str, host: str) -> bool:
    text = str(content or "")
    if not text.strip():
        return False
    for match in _CONSTRAINT_HOST_RE.finditer(text):
        raw = match.group(1).strip().lower().rstrip(".")
        if raw.startswith("."):
            pattern = f"*{raw}"
        else:
            pattern = raw
        if _match_domain_pattern(pattern, host):
            return True
        if not pattern.startswith("*") and host.endswith(f".{pattern}"):
            return True
    for content_re, host_re in _SEMANTIC_BLOCK_RULES:
        if content_re.search(text) and host_re.search(host):
            return True
    return False


async def auto_expand_scope_hosts(
    session: AsyncSession,
    engagement: Engagement,
    candidates: list[str],
) -> AutoExpandResult:
    """Filter newly discovered hosts and auto-add safe ones to scope + assets."""
    result = AutoExpandResult(enabled=auto_expand_enabled(engagement))
    if not result.enabled:
        return result
    cleaned: list[str] = []
    for raw in candidates:
        host = _normalize_candidate_host(raw)
        if host and host not in cleaned:
            cleaned.append(host)
    if not cleaned:
        return result
    existing = list(
        (
            await session.execute(
                select(ScopeRule).where(ScopeRule.engagement_id == engagement.id)
            )
        )
        .scalars()
        .all()
    )
    deny_rules = [row for row in existing if row.rule_effect is ScopeRuleEffect.DENY]
    allow_rules = [row for row in existing if row.rule_effect is ScopeRuleEffect.ALLOW]
    constraints = list(
        (
            await session.execute(
                select(EngagementConstraint).where(
                    EngagementConstraint.engagement_id == engagement.id,
                    EngagementConstraint.effect == ConstraintEffect.DENY,
                    EngagementConstraint.enabled.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    for host in cleaned:
        if any(_scope_rule_matches_host(rule, host) for rule in deny_rules):
            result.blocked[host] = "DENY_SCOPE_RULE"
            continue
        if any(constraint_blocks_host(row.content, host) for row in constraints):
            result.blocked[host] = "DENY_CONSTRAINT"
            continue
        if any(_scope_rule_matches_host(rule, host) for rule in allow_rules):
            continue
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None:
            match_type = ScopeMatchType.CIDR
            pattern = f"{host}/{'32' if ip.version == 4 else '128'}"
            asset_type = AssetType.IP
        else:
            match_type = ScopeMatchType.DOMAIN_WILDCARD
            pattern = host
            asset_type = AssetType.DOMAIN
        rule = ScopeRule(
            engagement_id=engagement.id,
            rule_effect=ScopeRuleEffect.ALLOW,
            match_type=match_type,
            pattern=pattern,
            priority=8,
            source=ScopeRuleSource.AUTO,
        )
        session.add(rule)
        allow_rules.append(rule)
        asset_id = await session.scalar(
            select(Asset.id).where(
                Asset.workspace_id == engagement.workspace_id,
                Asset.asset_type == asset_type,
                Asset.identifier == host,
                Asset.deleted_at.is_(None),
            )
        )
        if asset_id is None:
            asset_id = await upsert_asset(
                session,
                workspace_id=engagement.workspace_id,
                asset_type=asset_type,
                identifier=host,
                normalized_host=host,
                source=AssetSource.DISCOVERED,
                tags=["auto_scope"],
            )
        result.added_hosts.append(host)
        result.added_rules.append(rule)
        result.added_asset_ids.append(asset_id)
    if result.added_rules:
        engagement.scope_rules_initialized = True
        await session.flush()
    return result
