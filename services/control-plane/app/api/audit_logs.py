"""Read-only audit log endpoints (no update/delete by design)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from app.api.deps import require_permission
from app.core.envelope import envelope, pagination_meta
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.models.audit import AuditLog
from app.domain.schemas import AuditLogOut, Envelope

router = APIRouter(prefix="/workspaces/{workspace_id}/audit-logs", tags=["audit"])

_AUDIT_READ = Depends(require_permission(Permission.AUDIT_READ))


@router.get("", responses={200: {"model": Envelope[list[AuditLogOut]]}})
async def list_audit_logs(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: WorkspaceContext = _AUDIT_READ,
) -> dict[str, Any]:
    session = ctx.session
    total = int(
        (
            await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.workspace_id == ctx.workspace_id)
            )
        )
        or 0
    )
    rows = await session.execute(
        select(AuditLog)
        .where(AuditLog.workspace_id == ctx.workspace_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = [AuditLogOut.model_validate(row).model_dump(mode="json") for row in rows.scalars()]
    return envelope(
        items,
        get_request_id(request),
        pagination=pagination_meta(total=total, limit=limit, offset=offset),
    )
