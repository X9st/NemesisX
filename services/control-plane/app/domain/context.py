"""Workspace request context passed to handlers after RBAC checks."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import Role
from app.domain.models.identity import User


@dataclass(frozen=True, slots=True)
class WorkspaceContext:
    """Resolved caller identity + workspace role + request-scoped session."""

    user: User
    workspace_id: uuid.UUID
    role: Role
    session: AsyncSession
