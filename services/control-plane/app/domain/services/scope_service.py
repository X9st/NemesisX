"""Automatic engagement scope rules derived from the task target description."""

from __future__ import annotations

import ipaddress
import re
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


@dataclass(frozen=True, slots=True)
class ScopeRuleSpec:
    effect: ScopeRuleEffect
    match_type: ScopeMatchType
    pattern: str
    priority: int


def _extract_hosts(text: str | None) -> list[str]:
    if not text:
        return []
    hosts: list[str] = []

    def add(host: str) -> None:
        cleaned = host.strip().strip(".").lower()
        if cleaned and cleaned not in hosts:
            hosts.append(cleaned)

    for match in _URL_RE.finditer(text):
        raw = match.group(0).rstrip(".,;:!?)）】")
        try:
            parsed = urlsplit(raw)
        except ValueError:
            continue
        if parsed.hostname:
            add(parsed.hostname)
    for match in _IPV4_RE.finditer(text):
        try:
            ipaddress.ip_address(match.group(1))
        except ValueError:
            continue
        add(match.group(1))
    for match in _DOMAIN_RE.finditer(text):
        add(match.group(1))
    return hosts


def derive_scope_rules(text: str | None) -> list[ScopeRuleSpec]:
    """Derive ALLOW scope rules for every host/IP mentioned in the target text."""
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

    for host in _extract_hosts(text):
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


async def ensure_engagement_scope_rules(
    session: AsyncSession, engagement: Engagement
) -> list[ScopeRule]:
    """Ensure an engagement has scope rules; derive them from description if empty."""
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
        return existing
    specs = derive_scope_rules(engagement.description)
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


def scope_rule_to_dict(rule: ScopeRule) -> dict[str, object]:
    return {
        "id": str(rule.id),
        "effect": rule.rule_effect.value,
        "match_type": rule.match_type.value,
        "pattern": rule.pattern,
        "priority": int(rule.priority or 0),
    }
