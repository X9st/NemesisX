"""LLM router pool management endpoints (workspace-scoped endpoints)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DbSession, get_client_ip, require_permission
from app.core.config import get_settings
from app.core.crypto import VaultCryptoError, get_vault_cipher
from app.core.envelope import envelope
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.core.rbac import Permission, Role, has_permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import LlmHealthStatus
from app.domain.models.identity import SecretVault
from app.domain.models.infra import LlmEndpoint
from app.domain.schemas import (
    Envelope,
    LlmEndpointCreate,
    LlmEndpointOut,
    LlmEndpointProbeOut,
    LlmEndpointProbeRequest,
    LlmEndpointUpdate,
)
from app.domain.services.audit_service import record_audit
from app.domain.services.workspace_service import resolve_workspace_role
from app.engine.llm_probe import probe_llm_connection

workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/llm-endpoints", tags=["llm-endpoints"]
)
router = APIRouter(prefix="/llm-endpoints", tags=["llm-endpoints"])


def _validate_base_url(value: str) -> str:
    cleaned = value.strip().rstrip("/")
    if not cleaned.startswith(("http://", "https://")):
        raise BadRequestError("base_url must start with http:// or https://")
    return cleaned


async def _validate_secret(
    session: AsyncSession, secret_id: uuid.UUID | None, workspace_id: uuid.UUID
) -> None:
    if secret_id is None:
        return
    exists = await session.scalar(
        select(SecretVault.id).where(
            SecretVault.id == secret_id,
            SecretVault.workspace_id == workspace_id,
        )
    )
    if exists is None:
        raise BadRequestError("secret_vault_id does not reference a secret in this workspace")


async def _api_key_from_secret(
    session: AsyncSession, secret_id: uuid.UUID | None
) -> str | None:
    if secret_id is None:
        return None
    row = await session.get(SecretVault, secret_id)
    if row is None:
        return None
    try:
        plaintext = get_vault_cipher(get_settings().vault_master_key).decrypt(
            row.encrypted_payload
        )
        payload = json.loads(plaintext)
    except (VaultCryptoError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    for key in ("api_key", "key", "token", "value", "password"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


@workspace_router.get("", responses={200: {"model": Envelope[list[LlmEndpointOut]]}})
async def list_llm_endpoints(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    del workspace_id
    rows = (
        (
            await ctx.session.execute(
                select(LlmEndpoint)
                .where(
                    LlmEndpoint.workspace_id == ctx.workspace_id,
                    LlmEndpoint.deleted_at.is_(None),
                )
                .order_by(LlmEndpoint.created_at.asc(), LlmEndpoint.id.asc())
            )
        )
        .scalars()
        .all()
    )
    items = [LlmEndpointOut.model_validate(row).model_dump(mode="json") for row in rows]
    return envelope(items, get_request_id(request))


@workspace_router.post(
    "/test", responses={200: {"model": Envelope[LlmEndpointProbeOut]}}
)
async def test_llm_endpoint_draft(
    workspace_id: uuid.UUID,
    payload: LlmEndpointProbeRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_UPDATE)),
) -> dict[str, Any]:
    """Probe an unsaved endpoint config (ephemeral API key or stored secret)."""
    del workspace_id
    base_url = _validate_base_url(payload.base_url)
    api_key: str | None = None
    if payload.api_key and payload.api_key.strip():
        api_key = payload.api_key.strip()
    elif payload.secret_vault_id is not None:
        await _validate_secret(ctx.session, payload.secret_vault_id, ctx.workspace_id)
        api_key = await _api_key_from_secret(ctx.session, payload.secret_vault_id)
    result = await probe_llm_connection(
        provider=payload.provider.value,
        base_url=base_url,
        model_name=payload.model_name.strip(),
        api_key=api_key,
    )
    return envelope(result.to_dict(), get_request_id(request))


@workspace_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[LlmEndpointOut]}},
)
async def create_llm_endpoint(
    workspace_id: uuid.UUID,
    payload: LlmEndpointCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_UPDATE)),
) -> dict[str, Any]:
    del workspace_id
    base_url = _validate_base_url(payload.base_url)
    await _validate_secret(ctx.session, payload.secret_vault_id, ctx.workspace_id)
    endpoint = LlmEndpoint(
        workspace_id=ctx.workspace_id,
        name=payload.name.strip(),
        provider=payload.provider,
        tier=payload.tier,
        base_url=base_url,
        model_name=payload.model_name.strip(),
        secret_vault_id=payload.secret_vault_id,
        weight=payload.weight,
        health_status=LlmHealthStatus.HEALTHY,
    )
    ctx.session.add(endpoint)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="llm_endpoint.created",
        resource_type="llm_endpoint",
        resource_id=str(endpoint.id),
        after={
            "name": endpoint.name,
            "provider": endpoint.provider.value,
            "tier": endpoint.tier.value,
            "base_url": endpoint.base_url,
            "model_name": endpoint.model_name,
        },
    )
    return envelope(
        LlmEndpointOut.model_validate(endpoint).model_dump(mode="json"),
        get_request_id(request),
    )


async def _authorize_endpoint(
    session: AsyncSession,
    current_user: CurrentUser,
    endpoint_id: uuid.UUID,
    permission: Permission,
) -> tuple[LlmEndpoint, Role]:
    endpoint = await session.scalar(
        select(LlmEndpoint).where(
            LlmEndpoint.id == endpoint_id, LlmEndpoint.deleted_at.is_(None)
        )
    )
    if endpoint is None:
        raise NotFoundError("LLM endpoint not found")
    if endpoint.workspace_id is None:
        if not current_user.is_system_admin:
            raise NotFoundError("LLM endpoint not found")
        return endpoint, Role.SYSTEM_ADMIN
    role = await resolve_workspace_role(session, current_user, endpoint.workspace_id)
    if role is None:
        raise NotFoundError("LLM endpoint not found")
    if not has_permission(role, permission):
        raise ForbiddenError(
            f"Role {role.value} is not allowed to perform '{permission.value}'"
        )
    return endpoint, role


@router.patch("/{endpoint_id}", responses={200: {"model": Envelope[LlmEndpointOut]}})
async def update_llm_endpoint(
    endpoint_id: uuid.UUID,
    payload: LlmEndpointUpdate,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    endpoint, _role = await _authorize_endpoint(
        session, current_user, endpoint_id, Permission.WORKSPACE_UPDATE
    )
    changes = payload.model_dump(exclude_unset=True)
    if "base_url" in changes and changes["base_url"] is not None:
        changes["base_url"] = _validate_base_url(str(changes["base_url"]))
    if "secret_vault_id" in changes and changes["secret_vault_id"] is not None:
        if endpoint.workspace_id is None:
            raise BadRequestError("global endpoints cannot reference workspace secrets")
        await _validate_secret(session, changes["secret_vault_id"], endpoint.workspace_id)
    for field, value in changes.items():
        if value is None and field != "secret_vault_id":
            continue
        setattr(endpoint, field, value)
    if endpoint.health_status is LlmHealthStatus.HEALTHY:
        endpoint.cooldown_until = None
    await session.flush()
    await session.refresh(endpoint)
    await record_audit(
        session,
        workspace_id=endpoint.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="llm_endpoint.updated",
        resource_type="llm_endpoint",
        resource_id=str(endpoint.id),
        after={"fields": sorted(changes.keys())},
    )
    return envelope(
        LlmEndpointOut.model_validate(endpoint).model_dump(mode="json"),
        get_request_id(request),
    )


@router.delete("/{endpoint_id}")
async def delete_llm_endpoint(
    endpoint_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    endpoint, _role = await _authorize_endpoint(
        session, current_user, endpoint_id, Permission.WORKSPACE_UPDATE
    )
    endpoint.deleted_at = datetime.now(UTC)
    await session.flush()
    await record_audit(
        session,
        workspace_id=endpoint.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="llm_endpoint.deleted",
        resource_type="llm_endpoint",
        resource_id=str(endpoint.id),
        after={"name": endpoint.name},
    )
    return envelope(
        {"id": str(endpoint.id), "deleted": True}, get_request_id(request)
    )


@router.post(
    "/{endpoint_id}/test", responses={200: {"model": Envelope[LlmEndpointProbeOut]}}
)
async def test_llm_endpoint(
    endpoint_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    """Probe a saved endpoint using its stored credential."""
    endpoint, _role = await _authorize_endpoint(
        session, current_user, endpoint_id, Permission.WORKSPACE_UPDATE
    )
    api_key = await _api_key_from_secret(session, endpoint.secret_vault_id)
    result = await probe_llm_connection(
        provider=endpoint.provider.value,
        base_url=endpoint.base_url,
        model_name=endpoint.model_name,
        api_key=api_key,
    )
    await record_audit(
        session,
        workspace_id=endpoint.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="llm_endpoint.tested",
        resource_type="llm_endpoint",
        resource_id=str(endpoint.id),
        after={
            "ok": result.ok,
            "latency_ms": result.latency_ms,
            "status_code": result.status_code,
        },
    )
    return envelope(result.to_dict(), get_request_id(request))
