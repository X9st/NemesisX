"""Automatic engagement scope rules derived from the task target description."""

from __future__ import annotations

import ipaddress
import re
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ScopeMatchType, ScopeRuleEffect
from app.domain.models.asset import ScopeRule
from app.domain.models.engagement import Engagement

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
    }
