"""FastAPI dependencies: database session, JWT auth and RBAC guard."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.errors import ForbiddenError, NotFoundError, UnauthorizedError
from app.core.rbac import Permission, Role, has_permission
from app.domain.context import WorkspaceContext
from app.domain.models.engagement import Engagement
from app.domain.models.identity import User
from app.domain.services.workspace_service import resolve_workspace_role
from app.infra.db import get_db

if TYPE_CHECKING:
    from app.engine.runtime import EngineRuntime
    from app.events import EventBus

bearer_scheme = HTTPBearer(auto_error=False)

DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    session: DbSession,
) -> User:
    """Resolve the authenticated user from a Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Missing bearer token")
    try:
        payload = security.decode_access_token(credentials.credentials)
    except security.TokenError as exc:
        raise UnauthorizedError(str(exc)) from exc
    user = await session.get(User, payload.user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("User account is unavailable")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_client_ip(request: Request) -> str | None:
    """Best-effort client IP for audit records (direct peer address only)."""
    return request.client.host if request.client is not None else None


def require_permission(
    permission: Permission,
) -> Callable[..., Coroutine[Any, Any, WorkspaceContext]]:
    """Build a dependency enforcing a workspace-scoped permission.

    Non-members receive 404 (workspace existence is not disclosed); members
    whose role lacks the permission receive 403.
    """

    async def dependency(
        workspace_id: uuid.UUID,
        current_user: CurrentUser,
        session: DbSession,
    ) -> WorkspaceContext:
        role = await resolve_workspace_role(session, current_user, workspace_id)
        if role is None:
            raise NotFoundError("Workspace not found")
        if not has_permission(role, permission):
            raise ForbiddenError(
                f"Role {role.value} is not allowed to perform '{permission.value}'"
            )
        return WorkspaceContext(
            user=current_user,
            workspace_id=workspace_id,
            role=role,
            session=session,
        )

    return dependency


@dataclass(frozen=True, slots=True)
class EngagementContext:
    """Resolved engagement + caller identity + workspace role."""

    user: User
    engagement: Engagement
    role: Role
    session: AsyncSession


def require_engagement_permission(
    permission: Permission,
) -> Callable[..., Coroutine[Any, Any, EngagementContext]]:
    """Engagement-scoped RBAC guard; non-members receive 404."""

    async def dependency(
        engagement_id: uuid.UUID,
        current_user: CurrentUser,
        session: DbSession,
    ) -> EngagementContext:
        engagement = await session.scalar(
            select(Engagement).where(
                Engagement.id == engagement_id, Engagement.deleted_at.is_(None)
            )
        )
        if engagement is None:
            raise NotFoundError("Engagement not found")
        role = await resolve_workspace_role(session, current_user, engagement.workspace_id)
        if role is None:
            raise NotFoundError("Engagement not found")
        if not has_permission(role, permission):
            raise ForbiddenError(
                f"Role {role.value} is not allowed to perform '{permission.value}'"
            )
        return EngagementContext(
            user=current_user, engagement=engagement, role=role, session=session
        )

    return dependency


def get_engine(request: Request) -> EngineRuntime:
    """Return the application-scoped engine runtime."""
    engine = getattr(request.app.state, "engine", None)
    if engine is None:  # pragma: no cover - defensive
        raise RuntimeError("engine runtime is not configured")
    return engine  # type: ignore[no-any-return]


def get_event_bus(request: Request) -> EventBus:
    """Return the application-scoped event bus (in-memory or NATS)."""
    return get_engine(request).events
