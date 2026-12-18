"""Asset CRUD and DSL-driven search scoped to a workspace."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.domain.context import WorkspaceContext
from app.domain.dsl import compile_asset_query
from app.domain.models.asset import Asset
from app.domain.schemas import AssetAggregates, AssetCreate
from app.domain.services.audit_service import record_audit
from app.infra.repositories import AssetRepository


@dataclass(frozen=True, slots=True)
class AssetQueryResult:
    """Paginated query result plus aggregate statistics."""

    items: list[Asset]
    total: int
    aggregates: AssetAggregates


def normalize_host(identifier: str) -> str:
    """Derive a lowercase host from a URL, hostname, IP or CIDR identifier."""
    raw = identifier.strip()
    if not raw:
        return ""
    candidate = raw if "://" in raw else f"//{raw}"
    try:
        host = urlsplit(candidate).hostname
    except ValueError:
        host = None
    if not host:
        host = raw.lower()
    return host.strip().strip(".").lower()


def _apply_asset_fields(asset: Asset, data: AssetCreate, host: str) -> None:
    asset.asset_type = data.asset_type
    asset.identifier = data.identifier.strip()
    asset.normalized_host = host
    asset.port = data.port
    asset.tech_stack = list(data.tech_stack)
    asset.tags = list(data.tags)
    asset.custom_attrs = dict(data.custom_attrs)
    asset.source = data.source
    asset.external_ref_id = data.external_ref_id
    asset.risk_score = data.risk_score
    asset.last_seen_at = data.last_seen_at


async def create_asset(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    data: AssetCreate,
    actor_ip: str | None,
) -> Asset:
    repo = AssetRepository(session, ctx.workspace_id)
    identifier = data.identifier.strip()
    host = (data.normalized_host or normalize_host(identifier)).strip().lower()
    if not host:
        raise UnprocessableError("Unable to derive normalized_host from identifier")

    existing = await session.scalar(
        select(Asset).where(
            Asset.workspace_id == ctx.workspace_id,
            Asset.asset_type == data.asset_type,
            Asset.identifier == identifier,
        )
    )
    if existing is not None and existing.deleted_at is None:
        raise ConflictError(
            "An asset with this type and identifier already exists in the workspace"
        )

    if existing is not None:
        asset = existing
        asset.deleted_at = None
        _apply_asset_fields(asset, data, host)
    else:
        asset = Asset(workspace_id=ctx.workspace_id)
        _apply_asset_fields(asset, data, host)
        repo.add(asset)

    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "An asset with this type and identifier already exists in the workspace"
        ) from exc

    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="asset.created",
        resource_type="asset",
        resource_id=str(asset.id),
        after={
            "asset_type": asset.asset_type.value,
            "identifier": asset.identifier,
            "source": asset.source.value,
        },
    )
    return asset


async def get_asset(
    session: AsyncSession, *, ctx: WorkspaceContext, asset_id: uuid.UUID
) -> Asset:
    repo = AssetRepository(session, ctx.workspace_id)
    asset = await repo.get(asset_id)
    if asset is None:
        raise NotFoundError("Asset not found")
    return asset


async def query_assets(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    query: str,
    limit: int,
    offset: int,
) -> AssetQueryResult:
    """Run a DSL query inside the tenant boundary and compute aggregates."""
    compiled = compile_asset_query(query, workspace_id=ctx.workspace_id)
    repo = AssetRepository(session, ctx.workspace_id)

    item_stmt = (
        repo.base_select()
        .where(compiled.where)
        .order_by(Asset.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(item_stmt)).scalars().all())

    total_stmt = repo.scope(select(func.count()).select_from(Asset)).where(compiled.where)
    total = int((await session.execute(total_stmt)).scalar_one())

    type_stmt = (
        repo.scope(select(Asset.asset_type, func.count()).group_by(Asset.asset_type))
        .where(compiled.where)
    )
    by_type = {
        str(asset_type.value): int(count)
        for asset_type, count in (await session.execute(type_stmt)).all()
    }

    source_stmt = (
        repo.scope(select(Asset.source, func.count()).group_by(Asset.source))
        .where(compiled.where)
    )
    by_source = {
        str(source.value): int(count)
        for source, count in (await session.execute(source_stmt)).all()
    }

    risk_stmt = repo.scope(
        select(func.max(Asset.risk_score), func.avg(Asset.risk_score))
    ).where(compiled.where)
    max_risk, avg_risk = (await session.execute(risk_stmt)).one()

    aggregates = AssetAggregates(
        total=total,
        by_type=by_type,
        by_source=by_source,
        max_risk=float(max_risk) if max_risk is not None else None,
        avg_risk=round(float(avg_risk), 4) if avg_risk is not None else None,
    )
    return AssetQueryResult(items=items, total=total, aggregates=aggregates)
