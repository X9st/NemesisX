"""Workspace membership and RBAC role assignment."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.domain.context import WorkspaceContext
from app.domain.enums import WorkspaceRole
from app.domain.models.identity import User, WorkspaceMember
from app.domain.services.audit_service import record_audit


def _ensure_assignable(role: WorkspaceRole) -> None:
    if role is WorkspaceRole.SYSTEM_ADMIN:
        raise UnprocessableError(
            "SYSTEM_ADMIN cannot be assigned as a workspace membership role"
        )


async def list_members(
    session: AsyncSession, workspace_id: uuid.UUID
) -> list[tuple[WorkspaceMember, User]]:
    rows = await session.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.created_at.asc(), WorkspaceMember.id.asc())
    )
    return [(member, user) for member, user in rows.all()]


async def _get_membership(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> WorkspaceMember:
    member = await session.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    if member is None:
        raise NotFoundError("Workspace member not found")
    return member


async def _owner_count(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(WorkspaceMember)
        .where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.role == WorkspaceRole.WORKSPACE_OWNER,
        )
    )
    return int(count or 0)


async def add_member(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    email: str,
    role: WorkspaceRole,
    actor_ip: str | None,
) -> tuple[WorkspaceMember, User]:
    _ensure_assignable(role)
    normalized = email.strip().lower()
    user = await session.scalar(
        select(User).where(func.lower(User.email) == normalized)
    )
    if user is None or not user.is_active:
        raise NotFoundError("No active user found with that email")

    existing = await session.scalar(
        select(WorkspaceMember.id).where(
            WorkspaceMember.workspace_id == ctx.workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    if existing is not None:
        raise ConflictError("User is already a member of this workspace")

    member = WorkspaceMember(
        workspace_id=ctx.workspace_id, user_id=user.id, role=role
    )
    session.add(member)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("User is already a member of this workspace") from exc

    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="workspace.member.added",
        resource_type="workspace_member",
        resource_id=str(user.id),
        after={"email": user.email, "role": role.value},
    )
    return member, user


async def update_member_role(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    target_user_id: uuid.UUID,
    new_role: WorkspaceRole,
    actor_ip: str | None,
) -> tuple[WorkspaceMember, User]:
    _ensure_assignable(new_role)
    member = await _get_membership(session, ctx.workspace_id, target_user_id)
    user = await session.get(User, target_user_id)
    if user is None:
        raise NotFoundError("Workspace member not found")

    old_role = member.role
    if old_role is WorkspaceRole.WORKSPACE_OWNER and new_role is not WorkspaceRole.WORKSPACE_OWNER:
        if await _owner_count(session, ctx.workspace_id) <= 1:
            raise ConflictError("Cannot demote the last workspace owner")

    member.role = new_role
    await session.flush()
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="workspace.member.role_changed",
        resource_type="workspace_member",
        resource_id=str(target_user_id),
        before={"email": user.email, "role": old_role.value},
        after={"email": user.email, "role": new_role.value},
    )
    return member, user


async def remove_member(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    target_user_id: uuid.UUID,
    actor_ip: str | None,
) -> User:
    member = await _get_membership(session, ctx.workspace_id, target_user_id)
    user = await session.get(User, target_user_id)
    if user is None:
        raise NotFoundError("Workspace member not found")
    if member.role is WorkspaceRole.WORKSPACE_OWNER:
        if await _owner_count(session, ctx.workspace_id) <= 1:
            raise ConflictError("Cannot remove the last workspace owner")

    previous_role = member.role.value
    await session.delete(member)
    await session.flush()
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="workspace.member.removed",
        resource_type="workspace_member",
        resource_id=str(target_user_id),
        before={"email": user.email, "role": previous_role},
    )
    return user
