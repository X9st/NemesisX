"""Asset endpoints: creation, lookup and DSL-driven query."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import get_client_ip, require_permission
from app.core.envelope import envelope, pagination_meta
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.schemas import (
    AssetBulkDeleteOut,
    AssetBulkDeleteRequest,
    AssetCreate,
    AssetDimensionsOut,
    AssetOut,
    AssetQueryData,
    AssetQueryRequest,
    AssetUpdate,
    Envelope,
)
from app.domain.services import asset_service

router = APIRouter(prefix="/workspaces/{workspace_id}/assets", tags=["assets"])

_READ = Depends(require_permission(Permission.ASSET_READ))
_WRITE = Depends(require_permission(Permission.ASSET_WRITE))


def _asset_payload(asset: Any) -> dict[str, Any]:
    return AssetOut.model_validate(asset).model_dump(mode="json")


@router.post("/query", responses={200: {"model": Envelope[AssetQueryData]}})
async def query_assets(
    payload: AssetQueryRequest,
    request: Request,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    result = await asset_service.query_assets(
        ctx.session,
        ctx=ctx,
        query=payload.query,
        limit=payload.limit,
        offset=payload.offset,
        dimension=payload.dimension,
    )
    data = AssetQueryData(
        items=[AssetOut.model_validate(asset) for asset in result.items],
        aggregates=result.aggregates,
    )
    return envelope(
        data.model_dump(mode="json"),
        get_request_id(request),
        pagination=pagination_meta(
            total=result.total, limit=payload.limit, offset=payload.offset
        ),
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[AssetOut]}},
)
async def create_asset(
    payload: AssetCreate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    asset = await asset_service.create_asset(
        ctx.session,
        ctx=ctx,
        data=payload,
        actor_ip=get_client_ip(request),
    )
    return envelope(_asset_payload(asset), get_request_id(request))


@router.get("/dimensions", responses={200: {"model": Envelope[AssetDimensionsOut]}})
async def asset_dimensions(
    request: Request,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    total, dimensions = await asset_service.asset_dimension_counts(ctx.session, ctx=ctx)
    data = AssetDimensionsOut(total=total, dimensions=dimensions)
    return envelope(data.model_dump(mode="json"), get_request_id(request))


@router.get("/{asset_id}", responses={200: {"model": Envelope[AssetOut]}})
async def get_asset(
    asset_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    asset = await asset_service.get_asset(ctx.session, ctx=ctx, asset_id=asset_id)
    return envelope(_asset_payload(asset), get_request_id(request))


@router.patch("/{asset_id}", responses={200: {"model": Envelope[AssetOut]}})
async def update_asset(
    asset_id: uuid.UUID,
    payload: AssetUpdate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    asset = await asset_service.update_asset(
        ctx.session,
        ctx=ctx,
        asset_id=asset_id,
        data=payload,
        actor_ip=get_client_ip(request),
    )
    return envelope(_asset_payload(asset), get_request_id(request))


@router.delete("/{asset_id}")
async def delete_asset(
    asset_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    await asset_service.delete_asset(
        ctx.session,
        ctx=ctx,
        asset_id=asset_id,
        actor_ip=get_client_ip(request),
    )
    return envelope(
        {"id": str(asset_id), "deleted": True}, get_request_id(request)
    )


@router.post(
    "/bulk-delete", responses={200: {"model": Envelope[AssetBulkDeleteOut]}}
)
async def bulk_delete_assets(
    payload: AssetBulkDeleteRequest,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    deleted = await asset_service.bulk_delete_assets(
        ctx.session,
        ctx=ctx,
        asset_ids=list(payload.asset_ids),
        actor_ip=get_client_ip(request),
    )
    result = AssetBulkDeleteOut(
        deleted=len(deleted), ids=[row.id for row in deleted]
    )
    return envelope(result.model_dump(mode="json"), get_request_id(request))
