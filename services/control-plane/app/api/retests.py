"""Finding retest endpoints: deterministic playbook + AI adaptive fallback."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DbSession, get_client_ip, get_engine
from app.core.envelope import envelope
from app.core.errors import ForbiddenError, NotFoundError
from app.core.rbac import Permission, Role, has_permission
from app.core.request_context import get_request_id
from app.domain.models.finding import Finding, RetestRun
from app.domain.schemas import Envelope, ReplayResult, RetestOut, RetestRequest
from app.domain.services.audit_service import record_audit
from app.domain.services.workspace_service import resolve_workspace_role
from app.engine.retest import RetestOutcome, execute_retest
from app.engine.runner_bridge import ReplayOutcome

router = APIRouter(prefix="/findings", tags=["retests"])


async def _authorize_finding(
    session: AsyncSession,
    current_user: CurrentUser,
    finding_id: uuid.UUID,
    permission: Permission,
) -> tuple[Finding, Role]:
    finding = await session.scalar(
        select(Finding).where(Finding.id == finding_id, Finding.deleted_at.is_(None))
    )
    if finding is None:
        raise NotFoundError("Finding not found")
    role = await resolve_workspace_role(session, current_user, finding.workspace_id)
    if role is None:
        raise NotFoundError("Finding not found")
    if not has_permission(role, permission):
        raise ForbiddenError(
            f"Role {role.value} is not allowed to perform '{permission.value}'"
        )
    return finding, role


def _serialize_retest(
    run: RetestRun,
    *,
    reason: str = "",
    replay: ReplayOutcome | None = None,
) -> dict[str, Any]:
    replay_model = ReplayResult.model_validate(replay.to_dict()) if replay is not None else None
    payload = RetestOut.model_validate(run).model_copy(
        update={"reason": reason, "replay": replay_model}
    )
    return payload.model_dump(mode="json")


@router.post(
    "/{finding_id}/retests",
    status_code=201,
    responses={201: {"model": Envelope[RetestOut]}},
)
async def create_retest(
    finding_id: uuid.UUID,
    payload: RetestRequest,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    finding, _role = await _authorize_finding(
        session, current_user, finding_id, Permission.PLAYBOOK_EXECUTE_RETEST
    )
    del finding_id
    engine = get_engine(request)
    outcome: RetestOutcome = await execute_retest(
        session,
        finding=finding,
        gateway=engine.gateway,
        router=engine.router,
        triggered_by_user_id=current_user.id,
        mode=payload.mode,
        timeout_seconds=payload.timeout_seconds,
    )
    await record_audit(
        session,
        workspace_id=finding.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="finding.retest.executed",
        resource_type="finding",
        resource_id=str(finding.id),
        after={
            "retest_run_id": str(outcome.retest.id),
            "execution_mode": outcome.retest.execution_mode.value,
            "result": outcome.retest.result.value,
            "token_cost": outcome.retest.token_cost,
            "deterministic_result": (
                outcome.deterministic_result.value
                if outcome.deterministic_result is not None
                else None
            ),
            "finding_status": outcome.finding_status.value,
        },
    )
    return envelope(
        _serialize_retest(outcome.retest, reason=outcome.reason, replay=outcome.replay),
        get_request_id(request),
    )


@router.get(
    "/{finding_id}/retests",
    responses={200: {"model": Envelope[list[RetestOut]]}},
)
async def list_retests(
    finding_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    finding, _role = await _authorize_finding(
        session, current_user, finding_id, Permission.WORKSPACE_READ
    )
    rows = (
        (
            await session.execute(
                select(RetestRun)
                .where(RetestRun.finding_id == finding.id)
                .order_by(RetestRun.created_at.desc(), RetestRun.id.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    items = [_serialize_retest(row) for row in rows]
    return envelope(items, get_request_id(request))
