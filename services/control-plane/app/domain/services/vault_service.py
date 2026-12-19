"""Secret Vault: AES-256-GCM encryption at rest and audited reveal."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import VaultCipher, VaultCryptoError, get_vault_cipher
from app.core.errors import AppError, ConflictError, NotFoundError, UnprocessableError
from app.domain.context import WorkspaceContext
from app.domain.enums import SecretType
from app.domain.models.identity import SecretVault
from app.domain.models.infra import LlmEndpoint, NotificationChannel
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


async def update_secret(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    secret_id: uuid.UUID,
    name: str | None,
    payload: dict[str, Any] | None,
    metadata: dict[str, Any] | None,
    actor_ip: str | None,
) -> SecretVault:
    secret = await get_secret(session, ctx=ctx, secret_id=secret_id)
    before = {"name": secret.name, "secret_type": secret.secret_type.value}
    changed: list[str] = []
    if name is not None:
        cleaned = name.strip()
        if not cleaned:
            raise UnprocessableError("凭证名称不能为空")
        secret.name = cleaned
        changed.append("name")
    if payload is not None:
        secret.encrypted_payload = _cipher().encrypt(_serialize_payload(payload))
        changed.append("payload")
    if metadata is not None:
        secret.meta = dict(metadata)
        changed.append("metadata")
    await session.flush()
    await session.refresh(secret)
    await record_audit(
        session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=actor_ip,
        action="vault.secret.updated",
        resource_type="secret",
        resource_id=str(secret.id),
        before=before,
        after={
            "name": secret.name,
            "secret_type": secret.secret_type.value,
            "changed_fields": changed,
        },
    )
    return secret


async def _secret_references(
    session: AsyncSession, secret_id: uuid.UUID
) -> tuple[list[str], list[str]]:
    endpoint_names = list(
        (
            await session.execute(
                select(LlmEndpoint.name).where(
                    LlmEndpoint.secret_vault_id == secret_id,
                    LlmEndpoint.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    channel_names = list(
        (
            await session.execute(
                select(NotificationChannel.name).where(
                    NotificationChannel.secret_vault_id == secret_id,
                    NotificationChannel.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return endpoint_names, channel_names


async def delete_secret(
    session: AsyncSession,
    *,
    ctx: WorkspaceContext,
    secret_id: uuid.UUID,
    actor_ip: str | None,
) -> SecretVault:
    secret = await get_secret(session, ctx=ctx, secret_id=secret_id)
    endpoint_names, channel_names = await _secret_references(session, secret_id)
    if endpoint_names or channel_names:
        parts: list[str] = []
        if endpoint_names:
            shown = "、".join(f"「{name}」" for name in endpoint_names[:3])
            suffix = f" 等 {len(endpoint_names)} 个" if len(endpoint_names) > 3 else ""
            parts.append(f"模型路由端点{shown}{suffix}")
        if channel_names:
            shown = "、".join(f"「{name}」" for name in channel_names[:3])
            suffix = f" 等 {len(channel_names)} 个" if len(channel_names) > 3 else ""
            parts.append(f"通知渠道{shown}{suffix}")
        raise ConflictError(
            f"凭证正被{'、'.join(parts)}引用，请先修改或删除对应配置后再删除凭证"
        )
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
