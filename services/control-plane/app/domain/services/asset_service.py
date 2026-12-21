"""Asset CRUD and DSL-driven search scoped to a workspace."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.domain.context import WorkspaceContext
from app.domain.dsl import compile_asset_query
from app.domain.enums import AssetDimension
from app.domain.models.asset import Asset
from app.domain.schemas import AssetAggregates, AssetCreate, AssetUpdate
from app.domain.services.audit_service import record_audit
from app.infra.repositories import AssetRepository


@dataclass(frozen=True, slots=True)
class AssetQueryResult:
    """Paginated query result plus aggregate statistics."""

    items: list[Asset]
    total: int
    aggregates: AssetAggregates



_DIMENSION_VALUES: tuple[str, ...] = tuple(item.value for item in AssetDimension)


def classify_asset_dimension(
    *,
    asset_type: object,
    normalized_host: str,
    port: int | None,
    custom_attrs: dict[str, object] | None = None,
) -> str:
    """Map an asset row onto the six user-facing hierarchy dimensions."""
    attrs = custom_attrs if isinstance(custom_attrs, dict) else {}
    for key in ("dimension", "asset_dimension", "category"):
        raw = attrs.get(key)
        if isinstance(raw, str) and raw.strip().lower() in _DIMENSION_VALUES:
            return raw.strip().lower()
    raw_type = str(getattr(asset_type, "value", asset_type)).strip().lower()
    if raw_type in {"api_endpoint", "api", "endpoint"}:
        return AssetDimension.API.value
    if raw_type in {"web_app", "app", "web", "git_repo"}:
        return AssetDimension.APP.value
    if raw_type in {"ip", "cidr"}:
        return AssetDimension.IP.value
    if raw_type in {"service", "port"}:
        return AssetDimension.SERVICE.value
    if raw_type in {"subdomain", "sub_domain"}:
        return AssetDimension.SUBDOMAIN.value
    if raw_type in {"root_domain"}:
        return AssetDimension.ROOT_DOMAIN.value
    if raw_type == "domain":
        if port is not None:
            return AssetDimension.SERVICE.value
        return (
            AssetDimension.SUBDOMAIN.value
            if normalized_host.count(".") >= 2
            else AssetDimension.ROOT_DOMAIN.value
        )
    return AssetDimension.APP.value


def _dimension_condition(dimension: AssetDimension) -> ColumnElement[bool]:
    override = func.coalesce(
        Asset.custom_attrs["dimension"].as_string(),
        Asset.custom_attrs["asset_dimension"].as_string(),
        Asset.custom_attrs["category"].as_string(),
        "",
    )
    known = override.in_(_DIMENSION_VALUES)
    type_text = func.lower(cast(Asset.asset_type, String))
    dots = func.length(Asset.normalized_host) - func.length(
        func.replace(Asset.normalized_host, ".", "")
    )
    base_map = {
        AssetDimension.ROOT_DOMAIN: and_(
            type_text == "domain", Asset.port.is_(None), dots <= 1
        ),
        AssetDimension.SUBDOMAIN: and_(
            type_text == "domain", Asset.port.is_(None), dots >= 2
        ),
        AssetDimension.IP: type_text.in_(["ip", "cidr"]),
        AssetDimension.APP: type_text.in_(["web_app", "git_repo", "app", "web"]),
        AssetDimension.SERVICE: or_(
            type_text.in_(["service", "port"]),
            and_(type_text == "domain", Asset.port.is_not(None)),
        ),
        AssetDimension.API: type_text.in_(["api_endpoint", "api", "endpoint"]),
    }
    base = base_map[dimension]
    return or_(
        override == dimension.value,
        and_(~known, base),
    )


async def asset_dimension_counts(
    session: AsyncSession, *, ctx: WorkspaceContext
) -> tuple[int, dict[str, int]]:
    """Count live workspace assets per dimension using the shared mapping."""
    rows = (
        await session.execute(
            select(
                Asset.asset_type,
                Asset.normalized_host,
                Asset.port,
                Asset.custom_attrs,
            ).where(
                Asset.workspace_id == ctx.workspace_id,
                Asset.deleted_at.is_(None),
            )
        )
    ).all()
    counts = {dimension.value: 0 for dimension in AssetDimension}
    for asset_type, host, port, custom_attrs in rows:
        dimension = classify_asset_dimension(
            asset_type=asset_type,
            normalized_host=str(host or ""),
            port=port,
            custom_attrs=custom_attrs if isinstance(custom_attrs, dict) else {},
        )
        counts[dimension] = counts.get(dimension, 0) + 1
    return len(rows), counts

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


def _asset_snapshot(asset: Asset) -> dict[str, object]:
    return {
        "asset_type": asset.asset_type.value,
        "identifier": asset.identifier,
        "normalized_host": asset.normalized_host,
        "port": asset.port,
        "tech_stack": list(asset.tech_stack or []),
        "tags": list(asset.tags or []),
        "risk_score": asset.risk_score,
    }


async def update_asset(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    asset_id: uuid.UUID,
    data: AssetUpdate,
    actor_ip: str | None,
) -> Asset:
    asset = await get_asset(session, ctx=ctx, asset_id=asset_id)
    before = _asset_snapshot(asset)
    changes = data.model_dump(exclude_unset=True)
    new_type = asset.asset_type
    if "asset_type" in changes and changes["asset_type"] is not None:
        new_type = changes["asset_type"]
    new_identifier = asset.identifier
    if "identifier" in changes and changes["identifier"] is not None:
        new_identifier = str(changes["identifier"]).strip()
        if not new_identifier:
            raise UnprocessableError("资产标识不能为空")

    if new_type is not asset.asset_type or new_identifier != asset.identifier:
        conflict = await session.scalar(
            select(Asset.id).where(
                Asset.workspace_id == ctx.workspace_id,
                Asset.asset_type == new_type,
                Asset.identifier == new_identifier,
                Asset.id != asset.id,
            )
        )
        if conflict is not None:
            raise ConflictError(
                "An asset with this type and identifier already exists in the workspace"
            )
        asset.asset_type = new_type
        asset.identifier = new_identifier
        if "identifier" in changes:
            asset.normalized_host = normalize_host(new_identifier)

    if "port" in changes:
        asset.port = changes["port"]
    if "tech_stack" in changes and changes["tech_stack"] is not None:
        asset.tech_stack = list(changes["tech_stack"])
    if "tags" in changes and changes["tags"] is not None:
        asset.tags = list(changes["tags"])
    if "risk_score" in changes and changes["risk_score"] is not None:
        asset.risk_score = float(changes["risk_score"])
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "An asset with this type and identifier already exists in the workspace"
        ) from exc
    await session.refresh(asset)
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="asset.updated",
        resource_type="asset",
        resource_id=str(asset.id),
        before=before,
        after=_asset_snapshot(asset),
    )
    return asset


async def delete_asset(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    asset_id: uuid.UUID,
    actor_ip: str | None,
) -> Asset:
    asset = await get_asset(session, ctx=ctx, asset_id=asset_id)
    before = _asset_snapshot(asset)
    asset.deleted_at = datetime.now(UTC)
    await session.flush()
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="asset.deleted",
        resource_type="asset",
        resource_id=str(asset.id),
        before=before,
    )
    return asset


async def bulk_delete_assets(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    asset_ids: list[uuid.UUID],
    actor_ip: str | None,
) -> list[Asset]:
    rows = list(
        (
            await session.execute(
                select(Asset).where(
                    Asset.workspace_id == ctx.workspace_id,
                    Asset.deleted_at.is_(None),
                    Asset.id.in_(set(asset_ids)),
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return []
    now = datetime.now(UTC)
    for row in rows:
        row.deleted_at = now
    await session.flush()
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="asset.bulk_deleted",
        resource_type="asset",
        resource_id=None,
        after={
            "count": len(rows),
            "items": [
                {"id": str(row.id), "identifier": row.identifier}
                for row in rows[:50]
            ],
        },
    )
    return rows


async def query_assets(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    query: str,
    limit: int,
    offset: int,
    dimension: AssetDimension | None = None,
) -> AssetQueryResult:
    """Run a DSL query inside the tenant boundary and compute aggregates."""
    compiled = compile_asset_query(query, workspace_id=ctx.workspace_id)
    repo = AssetRepository(session, ctx.workspace_id)
    conditions = [compiled.where]
    if dimension is not None:
        conditions.append(_dimension_condition(dimension))

    item_stmt = (
        repo.base_select()
        .where(*conditions)
        .order_by(Asset.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(item_stmt)).scalars().all())

    total_stmt = repo.scope(select(func.count()).select_from(Asset)).where(*conditions)
    total = int((await session.execute(total_stmt)).scalar_one())

    type_stmt = (
        repo.scope(select(Asset.asset_type, func.count()).group_by(Asset.asset_type))
        .where(*conditions)
    )
    by_type = {
        str(asset_type.value): int(count)
        for asset_type, count in (await session.execute(type_stmt)).all()
    }

    source_stmt = (
        repo.scope(select(Asset.source, func.count()).group_by(Asset.source))
        .where(*conditions)
    )
    by_source = {
        str(source.value): int(count)
        for source, count in (await session.execute(source_stmt)).all()
    }

    risk_stmt = repo.scope(
        select(func.max(Asset.risk_score), func.avg(Asset.risk_score))
    ).where(*conditions)
    max_risk, avg_risk = (await session.execute(risk_stmt)).one()

    aggregates = AssetAggregates(
        total=total,
        by_type=by_type,
        by_source=by_source,
        max_risk=float(max_risk) if max_risk is not None else None,
        avg_risk=round(float(avg_risk), 4) if avg_risk is not None else None,
    )
    return AssetQueryResult(items=items, total=total, aggregates=aggregates)
