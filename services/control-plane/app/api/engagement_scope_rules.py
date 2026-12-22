"""Task-level scope rule CRUD with SafetyGateway hot policy sync."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request, status
from sqlalchemy import select

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    get_engine,
)
from app.api.engagement_planning import _READ, _WRITE, DeletedOut
from app.core.envelope import envelope
from app.core.errors import NotFoundError, UnprocessableError
from app.core.request_context import get_request_id
from app.domain.enums import ScopeRuleSource
from app.domain.models.asset import ScopeRule
from app.domain.schemas import (
    EngagementScopeRuleCreate,
    EngagementScopeRuleOut,
    EngagementScopeRuleUpdate,
    Envelope,
)
from app.domain.services.audit_service import record_audit
from app.domain.services.scope_service import (
    normalize_scope_rule,
    sync_engagement_policy_to_runners,
)

engagement_router = APIRouter(prefix="/engagements", tags=["engagements"])


async def _get_scope_rule(ctx: EngagementContext, rule_id: uuid.UUID) -> ScopeRule:
    row = await ctx.session.scalar(
        select(ScopeRule).where(
            ScopeRule.id == rule_id,
            ScopeRule.engagement_id == ctx.engagement.id,
        )
    )
    if row is None:
        raise NotFoundError("范围规则不存在")
    return row


def _scope_rule_payload(row: ScopeRule) -> dict[str, Any]:
    return EngagementScopeRuleOut(
        id=row.id,
        engagement_id=row.engagement_id,
        effect=row.rule_effect,
        match_type=row.match_type,
        pattern=row.pattern,
        priority=int(row.priority or 0),
        source=row.source,
        created_at=row.created_at,
        updated_at=row.updated_at,
    ).model_dump(mode="json")


# ---------------------------------------------------------------------------
# Scope rules (ALLOW / DENY, hot-synced to SafetyGateway)
# ---------------------------------------------------------------------------
async def _sync_scope_policy(request: Request, engagement_id: uuid.UUID) -> int:
    engine = get_engine(request)
    return await sync_engagement_policy_to_runners(engine, engagement_id)


@engagement_router.get(
    "/{engagement_id}/scope-rules",
    responses={200: {"model": Envelope[list[EngagementScopeRuleOut]]}},
)
async def list_engagement_scope_rules(
    engagement_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = _READ,
) -> dict[str, Any]:
    del engagement_id
    rows = (
        (
            await ctx.session.execute(
                select(ScopeRule)
                .where(ScopeRule.engagement_id == ctx.engagement.id)
                .order_by(ScopeRule.priority.desc(), ScopeRule.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return envelope(
        [_scope_rule_payload(row) for row in rows],
        get_request_id(request),
    )


@engagement_router.post(
    "/{engagement_id}/scope-rules",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[EngagementScopeRuleOut]}},
)
async def create_engagement_scope_rule(
    engagement_id: uuid.UUID,
    payload: EngagementScopeRuleCreate,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    try:
        spec = normalize_scope_rule(
            effect=payload.effect,
            match_type=payload.match_type,
            pattern=payload.pattern,
            priority=payload.priority,
        )
    except ValueError as exc:
        raise UnprocessableError(str(exc)) from exc
    row = ScopeRule(
        engagement_id=ctx.engagement.id,
        rule_effect=spec.effect,
        match_type=spec.match_type,
        pattern=spec.pattern,
        priority=spec.priority,
        source=ScopeRuleSource.MANUAL,
    )
    ctx.engagement.scope_rules_initialized = True
    ctx.session.add(row)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.scope_rule.created",
        resource_type="scope_rule",
        resource_id=str(row.id),
        after=_scope_rule_payload(row),
    )
    await ctx.session.commit()
    await _sync_scope_policy(request, ctx.engagement.id)
    return envelope(_scope_rule_payload(row), get_request_id(request))


@engagement_router.patch(
    "/{engagement_id}/scope-rules/{rule_id}",
    responses={200: {"model": Envelope[EngagementScopeRuleOut]}},
)
async def update_engagement_scope_rule(
    engagement_id: uuid.UUID,
    rule_id: uuid.UUID,
    payload: EngagementScopeRuleUpdate,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = await _get_scope_rule(ctx, rule_id)
    before = _scope_rule_payload(row)
    changes = payload.model_dump(exclude_unset=True)
    effect = changes.get("effect") or row.rule_effect
    match_type = changes.get("match_type") or row.match_type
    pattern = changes.get("pattern") if "pattern" in changes else row.pattern
    raw_priority = changes.get("priority")
    priority = (
        raw_priority if isinstance(raw_priority, int) else int(row.priority or 0)
    )
    try:
        spec = normalize_scope_rule(
            effect=effect,
            match_type=match_type,
            pattern=str(pattern or ""),
            priority=priority,
        )
    except ValueError as exc:
        raise UnprocessableError(str(exc)) from exc
    row.rule_effect = spec.effect
    row.match_type = spec.match_type
    row.pattern = spec.pattern
    row.priority = spec.priority
    ctx.engagement.scope_rules_initialized = True
    await ctx.session.flush()
    await ctx.session.refresh(row)
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.scope_rule.updated",
        resource_type="scope_rule",
        resource_id=str(row.id),
        before=before,
        after=_scope_rule_payload(row),
    )
    await ctx.session.commit()
    await _sync_scope_policy(request, ctx.engagement.id)
    return envelope(_scope_rule_payload(row), get_request_id(request))


@engagement_router.delete(
    "/{engagement_id}/scope-rules/{rule_id}",
    responses={200: {"model": Envelope[DeletedOut]}},
)
async def delete_engagement_scope_rule(
    engagement_id: uuid.UUID,
    rule_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = _WRITE,
) -> dict[str, Any]:
    del engagement_id
    row = await _get_scope_rule(ctx, rule_id)
    before = _scope_rule_payload(row)
    ctx.engagement.scope_rules_initialized = True
    await ctx.session.delete(row)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.scope_rule.deleted",
        resource_type="scope_rule",
        resource_id=str(row.id),
        before=before,
    )
    await ctx.session.commit()
    await _sync_scope_policy(request, ctx.engagement.id)
    return envelope(
        DeletedOut(id=row.id).model_dump(mode="json"), get_request_id(request)
    )
