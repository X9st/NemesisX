"""Tenant-scoped repository base class.

Every query issued through a TenantRepository is constrained to the
workspace id captured at construction time. This makes cross-tenant reads
and writes structurally impossible even if a service forgets a filter.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession


class TenantScopeViolation(RuntimeError):
    """Raised when code attempts to attach an entity of another tenant."""


class TenantRepository[ModelT]:
    """Base repository that enforces ``workspace_id`` on every operation."""

    model: type[Any]

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    def _has_soft_delete(self) -> bool:
        return "deleted_at" in self.model.__table__.c

    def scope(self, stmt: Select[Any]) -> Select[Any]:
        """Append the mandatory tenant (and soft-delete) predicates."""
        stmt = stmt.where(self.model.workspace_id == self.workspace_id)
        if self._has_soft_delete():
            stmt = stmt.where(self.model.__table__.c["deleted_at"].is_(None))
        return stmt

    def base_select(self) -> Select[Any]:
        return self.scope(select(self.model))

    async def get(self, entity_id: uuid.UUID) -> ModelT | None:
        stmt = self.base_select().where(self.model.id == entity_id)
        result = await self.session.execute(stmt)
        return cast(ModelT | None, result.scalar_one_or_none())

    async def list(self, *, limit: int = 50, offset: int = 0) -> list[ModelT]:
        stmt = self.base_select().order_by(self.model.id.desc()).limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return [cast(ModelT, row) for row in result.scalars().all()]

    async def count(self) -> int:
        stmt = self.base_select().with_only_columns(func.count())
        total = (await self.session.execute(stmt)).scalar_one()
        return int(total)

    def add(self, entity: ModelT) -> ModelT:
        """Attach a new entity after verifying it belongs to this tenant."""
        if getattr(entity, "workspace_id", None) != self.workspace_id:
            raise TenantScopeViolation(
                f"{type(entity).__name__} does not belong to workspace {self.workspace_id}"
            )
        self.session.add(entity)
        return entity
