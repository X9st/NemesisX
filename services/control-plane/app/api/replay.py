"""Manual HTTP replay through the runner SafetyGateway."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    get_engine,
    require_engagement_permission,
)
from app.core.envelope import envelope
from app.core.errors import (
    BadRequestError,
    GatewayTimeoutError,
    ServiceUnavailableError,
)
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.schemas import Envelope, ProblemDetails, ReplayRequest, ReplayResult
from app.domain.services.audit_service import record_audit
from app.engine.runner_bridge import RunnerCommandTimeout, RunnerUnavailableError

router = APIRouter(prefix="/engagements", tags=["replay"])


@router.post(
    "/{engagement_id}/replay",
    responses={
        200: {"model": Envelope[ReplayResult]},
        400: {"model": ProblemDetails},
        503: {"model": ProblemDetails},
        504: {"model": ProblemDetails},
    },
)
async def replay_http_endpoint(
    engagement_id: uuid.UUID,
    payload: ReplayRequest,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    """Re-send an HTTP request through the engagement's runner safety gateway."""
    del engagement_id
    engine = get_engine(request)
    try:
        outcome = await engine.gateway.replay_http(
            engagement_id=str(ctx.engagement.id),
            checkpoint_node_id=(
                str(payload.checkpoint_node_id) if payload.checkpoint_node_id else None
            ),
            method=payload.method,
            url=payload.url,
            headers=payload.headers,
            body=payload.body,
            timeout_seconds=payload.timeout_seconds,
        )
    except RunnerUnavailableError as exc:
        raise ServiceUnavailableError(str(exc)) from exc
    except RunnerCommandTimeout as exc:
        raise GatewayTimeoutError(str(exc)) from exc
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc

    result = ReplayResult(
        status_code=outcome.status_code,
        headers=outcome.headers,
        body=outcome.body,
        blocked=outcome.blocked,
        block_reason=outcome.block_reason,
        duration_ms=outcome.duration_ms,
        evidence_sha256=outcome.evidence_sha256,
        url=outcome.url,
        method=outcome.method,
    )
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.replay.http",
        resource_type="engagement",
        resource_id=str(ctx.engagement.id),
        after={
            "method": result.method,
            "url": result.url,
            "status_code": result.status_code,
            "blocked": result.blocked,
            "block_reason": result.block_reason,
            "header_names": sorted(payload.headers.keys()),
            "checkpoint_node_id": (
                str(payload.checkpoint_node_id) if payload.checkpoint_node_id else None
            ),
        },
    )
    return envelope(result.model_dump(mode="json"), get_request_id(request))
