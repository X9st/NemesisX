"""Workspace lifecycle and role resolution."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.ids import uuid7
from app.core.rbac import Role
from app.domain.context import WorkspaceContext
from app.domain.enums import EngagementStatus, WorkspaceRole
from app.domain.models.engagement import Engagement
from app.domain.models.identity import User, Workspace, WorkspaceMember
from app.domain.services.audit_service import record_audit
from app.domain.services.builtin_skills import ensure_builtin_skills

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    base = _SLUG_RE.sub("-", name.strip().lower()).strip("-")[:48]
    if len(base) < 2:
        base = f"{base or 'ws'}-ws"
    return base


async def resolve_workspace_role(
    session: AsyncSession, user: User, workspace_id: uuid.UUID
) -> Role | None:
    """Return the caller's effective role in the workspace, or None if absent."""
    workspace = await session.scalar(
        select(Workspace.id).where(
            Workspace.id == workspace_id, Workspace.deleted_at.is_(None)
        )
    )
    if workspace is None:
        return None
    if user.is_system_admin:
        return Role.SYSTEM_ADMIN
    membership = await session.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    return Role(membership.value) if membership is not None else None


async def create_workspace(
    session: AsyncSession,
    *,
    user: User,
    name: str,
    slug: str | None,
    quota_config: dict[str, Any],
    actor_ip: str | None,
) -> Workspace:
    """Create a workspace and enroll the creator as its first owner."""
    raw_slug = slug or _slugify(name)
    existing = await session.scalar(select(Workspace.id).where(Workspace.slug == raw_slug))
    if existing is not None:
        if slug is not None:
            raise ConflictError(f"Workspace slug {raw_slug!r} is already taken")
        raw_slug = f"{raw_slug}-{uuid7().hex[:6]}"

    workspace = Workspace(slug=raw_slug, name=name.strip(), quota_config=quota_config)
    session.add(workspace)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Workspace slug {raw_slug!r} is already taken") from exc

    session.add(
        WorkspaceMember(
            workspace_id=workspace.id,
            user_id=user.id,
            role=WorkspaceRole.WORKSPACE_OWNER,
        )
    )
    await session.flush()
    await ensure_builtin_skills(session, workspace.id)
    await record_audit(
        session,
        workspace_id=workspace.id,
        actor_user_id=user.id,
        actor_ip=actor_ip,
        action="workspace.created",
        resource_type="workspace",
        resource_id=str(workspace.id),
        after={"name": workspace.name, "slug": workspace.slug},
    )
    return workspace


async def list_workspaces_for_user(
    session: AsyncSession, user: User
) -> list[tuple[Workspace, str]]:
    """List workspaces visible to the user paired with their effective role."""
    if user.is_system_admin:
        result = await session.execute(
            select(Workspace)
            .where(Workspace.deleted_at.is_(None))
            .order_by(Workspace.created_at.asc(), Workspace.id.asc())
        )
        return [(ws, Role.SYSTEM_ADMIN.value) for ws in result.scalars().all()]

    result = await session.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(
            Workspace.deleted_at.is_(None),
            WorkspaceMember.user_id == user.id,
        )
        .order_by(Workspace.created_at.asc(), Workspace.id.asc())
    )
    return [(ws, role.value) for ws, role in result.all()]


async def get_workspace(session: AsyncSession, workspace_id: uuid.UUID) -> Workspace:
    """Load a non-deleted workspace or raise 404."""
    workspace = await session.scalar(
        select(Workspace).where(
            Workspace.id == workspace_id, Workspace.deleted_at.is_(None)
        )
    )
    if workspace is None:
        raise NotFoundError("Workspace not found")
    return workspace


async def update_workspace(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    name: str | None,
    quota_config: dict[str, Any] | None,
    actor_ip: str | None,
) -> Workspace:
    workspace = await get_workspace(session, ctx.workspace_id)
    before: dict[str, Any] = {"name": workspace.name, "quota_config": workspace.quota_config}
    if name is not None:
        workspace.name = name.strip()
    if quota_config is not None:
        workspace.quota_config = quota_config
    await session.flush()
    await session.refresh(workspace)
    await record_audit(
        session,
        workspace_id=workspace.id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="workspace.updated",
        resource_type="workspace",
        resource_id=str(workspace.id),
        before=before,
        after={"name": workspace.name, "quota_config": workspace.quota_config},
    )
    return workspace


_ACTIVE_ENGAGEMENT_STATUSES = (
    EngagementStatus.QUEUED,
    EngagementStatus.RUNNING,
    EngagementStatus.PAUSED,
    EngagementStatus.DEGRADED,
)


async def _visible_workspace_count(session: AsyncSession, user: User) -> int:
    if user.is_system_admin:
        stmt = (
            select(func.count())
            .select_from(Workspace)
            .where(Workspace.deleted_at.is_(None))
        )
    else:
        stmt = (
            select(func.count())
            .select_from(Workspace)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(
                Workspace.deleted_at.is_(None),
                WorkspaceMember.user_id == user.id,
            )
        )
    return int(await session.scalar(stmt) or 0)


async def delete_workspace(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    actor_ip: str | None,
) -> Workspace:
    workspace = await get_workspace(session, ctx.workspace_id)
    active_engagements = int(
        await session.scalar(
            select(func.count())
            .select_from(Engagement)
            .where(
                Engagement.workspace_id == workspace.id,
                Engagement.deleted_at.is_(None),
                Engagement.status.in_(_ACTIVE_ENGAGEMENT_STATUSES),
            )
        )
        or 0
    )
    if active_engagements > 0:
        raise ConflictError(
            "工作空间存在进行中的渗透任务，请先停止或取消任务后再删除"
        )
    if await _visible_workspace_count(session, ctx.user) <= 1:
        raise ConflictError("至少保留一个工作空间，无法删除唯一的工作空间")
    workspace.deleted_at = datetime.now(UTC)
    await session.flush()
    await record_audit(
        session,
        workspace_id=workspace.id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="workspace.deleted",
        resource_type="workspace",
        resource_id=str(workspace.id),
        before={"name": workspace.name, "slug": workspace.slug},
    )
    return workspace
