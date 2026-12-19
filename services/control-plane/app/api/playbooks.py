"""Playbook library endpoints: list, fetch and edit compiled YAML scripts."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DbSession, get_client_ip, require_permission
from app.core.envelope import envelope
from app.core.errors import ForbiddenError, NotFoundError
from app.core.rbac import Permission, Role, has_permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.models.finding import Playbook
from app.domain.schemas import Envelope, PlaybookOut, PlaybookUpdateRequest
from app.domain.services.audit_service import record_audit
from app.domain.services.workspace_service import resolve_workspace_role

workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/playbooks", tags=["playbooks"]
)
router = APIRouter(prefix="/playbooks", tags=["playbooks"])


@workspace_router.get(
    "", responses={200: {"model": Envelope[list[PlaybookOut]]}}
)
async def list_playbooks(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    del workspace_id
    rows = (
        (
            await ctx.session.execute(
                select(Playbook)
                .where(
                    Playbook.workspace_id == ctx.workspace_id,
                    Playbook.deleted_at.is_(None),
                )
                .order_by(Playbook.updated_at.desc(), Playbook.id.desc())
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    items = [PlaybookOut.model_validate(row).model_dump(mode="json") for row in rows]
    return envelope(items, get_request_id(request))


async def _load_playbook(
    session: AsyncSession, current_user: CurrentUser, playbook_id: uuid.UUID
) -> tuple[Playbook, Role]:
    playbook = await session.scalar(
        select(Playbook).where(
            Playbook.id == playbook_id, Playbook.deleted_at.is_(None)
        )
    )
    if playbook is None:
        raise NotFoundError("Playbook not found")
    role = await resolve_workspace_role(session, current_user, playbook.workspace_id)
    if role is None:
        raise NotFoundError("Playbook not found")
    return playbook, role


@router.get("/{playbook_id}", responses={200: {"model": Envelope[PlaybookOut]}})
async def get_playbook(
    playbook_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    playbook, role = await _load_playbook(session, current_user, playbook_id)
    if not has_permission(role, Permission.WORKSPACE_READ):
        raise ForbiddenError(f"Role {role.value} is not allowed to read playbooks")
    return envelope(
        PlaybookOut.model_validate(playbook).model_dump(mode="json"),
        get_request_id(request),
    )


@router.put("/{playbook_id}", responses={200: {"model": Envelope[PlaybookOut]}})
async def update_playbook(
    playbook_id: uuid.UUID,
    payload: PlaybookUpdateRequest,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    playbook, role = await _load_playbook(session, current_user, playbook_id)
    if not has_permission(role, Permission.PLAYBOOK_EXECUTE_RETEST):
        raise ForbiddenError(
            f"Role {role.value} is not allowed to edit playbooks"
        )
    old_version = playbook.version
    playbook.script_content = payload.script_content
    playbook.version = old_version + 1
    playbook.is_verified = False
    playbook.last_run_status = None
    await session.flush()
    await session.refresh(playbook)
    await record_audit(
        session,
        workspace_id=playbook.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="playbook.updated",
        resource_type="playbook",
        resource_id=str(playbook.id),
        before={"version": old_version},
        after={"version": playbook.version, "verified_reset": True},
    )
    return envelope(
        PlaybookOut.model_validate(playbook).model_dump(mode="json"),
        get_request_id(request),
    )


@router.delete("/{playbook_id}")
async def delete_playbook(
    playbook_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    playbook, role = await _load_playbook(session, current_user, playbook_id)
    if not has_permission(role, Permission.PLAYBOOK_EXECUTE_RETEST):
        raise ForbiddenError(f"Role {role.value} is not allowed to delete playbooks")
    playbook.deleted_at = datetime.now(UTC)
    await session.flush()
    await record_audit(
        session,
        workspace_id=playbook.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="playbook.deleted",
        resource_type="playbook",
        resource_id=str(playbook.id),
        before={
            "finding_id": str(playbook.finding_id),
            "version": playbook.version,
            "format": playbook.format.value,
        },
    )
    return envelope(
        {"id": str(playbook.id), "deleted": True}, get_request_id(request)
    )
