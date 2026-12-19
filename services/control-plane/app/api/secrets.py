"""Secret Vault endpoints: encrypted storage, metadata listing and reveal."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import get_client_ip, require_permission
from app.core.envelope import envelope, pagination_meta
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.models.identity import SecretVault
from app.domain.schemas import Envelope, SecretCreate, SecretOut, SecretRevealOut, SecretUpdate
from app.domain.services import vault_service

router = APIRouter(prefix="/workspaces/{workspace_id}/secrets", tags=["secret-vault"])

_VAULT = Depends(require_permission(Permission.VAULT_MANAGE_SECRETS))


def _secret_payload(secret: SecretVault) -> dict[str, Any]:
    return SecretOut(
        id=secret.id,
        name=secret.name,
        secret_type=secret.secret_type,
        metadata=secret.meta,
        created_at=secret.created_at,
        updated_at=secret.updated_at,
    ).model_dump(mode="json")


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[SecretOut]}},
)
async def create_secret(
    payload: SecretCreate,
    request: Request,
    ctx: WorkspaceContext = _VAULT,
) -> dict[str, Any]:
    secret = await vault_service.create_secret(
        ctx.session,
        ctx=ctx,
        name=payload.name,
        secret_type=payload.secret_type,
        payload=payload.payload,
        metadata=payload.metadata,
        actor_ip=get_client_ip(request),
    )
    return envelope(_secret_payload(secret), get_request_id(request))


@router.get("", responses={200: {"model": Envelope[list[SecretOut]]}})
async def list_secrets(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: WorkspaceContext = _VAULT,
) -> dict[str, Any]:
    secrets, total = await vault_service.list_secrets(
        ctx.session, ctx=ctx, limit=limit, offset=offset
    )
    items = [_secret_payload(secret) for secret in secrets]
    return envelope(
        items,
        get_request_id(request),
        pagination=pagination_meta(total=total, limit=limit, offset=offset),
    )


@router.get("/{secret_id}", responses={200: {"model": Envelope[SecretOut]}})
async def get_secret(
    secret_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _VAULT,
) -> dict[str, Any]:
    secret = await vault_service.get_secret(ctx.session, ctx=ctx, secret_id=secret_id)
    return envelope(_secret_payload(secret), get_request_id(request))


@router.post(
    "/{secret_id}/reveal", responses={200: {"model": Envelope[SecretRevealOut]}}
)
async def reveal_secret(
    secret_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _VAULT,
) -> dict[str, Any]:
    secret, payload = await vault_service.reveal_secret(
        ctx.session,
        ctx=ctx,
        secret_id=secret_id,
        actor_ip=get_client_ip(request),
    )
    body = SecretRevealOut(
        id=secret.id,
        name=secret.name,
        secret_type=secret.secret_type,
        payload=payload,
    )
    return envelope(body.model_dump(mode="json"), get_request_id(request))


@router.patch("/{secret_id}", responses={200: {"model": Envelope[SecretOut]}})
async def update_secret(
    secret_id: uuid.UUID,
    payload: SecretUpdate,
    request: Request,
    ctx: WorkspaceContext = _VAULT,
) -> dict[str, Any]:
    secret = await vault_service.update_secret(
        ctx.session,
        ctx=ctx,
        secret_id=secret_id,
        name=payload.name,
        payload=payload.payload,
        metadata=payload.metadata,
        actor_ip=get_client_ip(request),
    )
    return envelope(_secret_payload(secret), get_request_id(request))


@router.delete("/{secret_id}")
async def delete_secret(
    secret_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _VAULT,
) -> dict[str, Any]:
    await vault_service.delete_secret(
        ctx.session,
        ctx=ctx,
        secret_id=secret_id,
        actor_ip=get_client_ip(request),
    )
    return envelope(
        {"id": str(secret_id), "deleted": True}, get_request_id(request)
    )
