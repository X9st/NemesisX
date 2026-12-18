"""Secret Vault: AES-256-GCM encryption at rest and audited reveal."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import VaultCipher, VaultCryptoError, get_vault_cipher
from app.core.errors import AppError, NotFoundError, UnprocessableError
from app.domain.context import WorkspaceContext
from app.domain.enums import SecretType
from app.domain.models.identity import SecretVault
from app.domain.services.audit_service import record_audit
from app.infra.repositories import SecretVaultRepository

MAX_SECRET_PAYLOAD_BYTES = 64 * 1024
_MAX_LIST_LIMIT = 200


def _cipher() -> VaultCipher:
    return get_vault_cipher(get_settings().vault_master_key)


def _serialize_payload(payload: dict[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if len(text.encode("utf-8")) > MAX_SECRET_PAYLOAD_BYTES:
        raise UnprocessableError(
            f"Secret payload exceeds the {MAX_SECRET_PAYLOAD_BYTES} byte limit"
        )
    return text


async def create_secret(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    name: str,
    secret_type: SecretType,
    payload: dict[str, Any],
    metadata: dict[str, Any],
    actor_ip: str | None,
) -> SecretVault:
    repo = SecretVaultRepository(session, ctx.workspace_id)
    plaintext = _serialize_payload(payload)
    encrypted = _cipher().encrypt(plaintext)

    secret = SecretVault(
        workspace_id=ctx.workspace_id,
        name=name.strip(),
        secret_type=secret_type,
        encrypted_payload=encrypted,
        meta=metadata,
    )
    repo.add(secret)
    await session.flush()
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="vault.secret.created",
        resource_type="secret",
        resource_id=str(secret.id),
        after={"name": secret.name, "secret_type": secret.secret_type.value},
    )
    return secret


async def list_secrets(
    session: AsyncSession, *, ctx: WorkspaceContext, limit: int = 100, offset: int = 0
) -> tuple[list[SecretVault], int]:
    repo = SecretVaultRepository(session, ctx.workspace_id)
    limited = min(max(limit, 1), _MAX_LIST_LIMIT)
    items = await repo.list(limit=limited, offset=max(offset, 0))
    total = await repo.count()
    return items, total


async def get_secret(
    session: AsyncSession, *, ctx: WorkspaceContext, secret_id: uuid.UUID
) -> SecretVault:
    repo = SecretVaultRepository(session, ctx.workspace_id)
    secret = await repo.get(secret_id)
    if secret is None:
        raise NotFoundError("Secret not found")
    return secret


async def reveal_secret(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    secret_id: uuid.UUID,
    actor_ip: str | None,
) -> tuple[SecretVault, dict[str, Any]]:
    secret = await get_secret(session, ctx=ctx, secret_id=secret_id)
    try:
        decrypted = _cipher().decrypt(secret.encrypted_payload)
    except VaultCryptoError as exc:
        raise AppError("Stored secret could not be decrypted") from exc
    try:
        payload = json.loads(decrypted)
    except json.JSONDecodeError as exc:
        raise AppError("Stored secret is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise AppError("Stored secret payload has an unexpected shape")

    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="vault.secret.revealed",
        resource_type="secret",
        resource_id=str(secret.id),
        after={"name": secret.name, "secret_type": secret.secret_type.value},
    )
    return secret, payload


async def delete_secret(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    secret_id: uuid.UUID,
    actor_ip: str | None,
) -> SecretVault:
    secret = await get_secret(session, ctx=ctx, secret_id=secret_id)
    secret.deleted_at = datetime.now(UTC)
    await session.flush()
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="vault.secret.deleted",
        resource_type="secret",
        resource_id=str(secret.id),
        before={"name": secret.name, "secret_type": secret.secret_type.value},
    )
    return secret
