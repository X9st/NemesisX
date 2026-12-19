"""Notification channel endpoints and test delivery."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, DbSession, get_client_ip, require_permission
from app.core.config import get_settings
from app.core.crypto import get_vault_cipher
from app.core.envelope import envelope
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.core.rbac import Permission, Role, has_permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import NotificationChannelType
from app.domain.models.identity import SecretVault
from app.domain.models.infra import NotificationChannel
from app.domain.models.infra import NotificationRule as NotificationRuleRow
from app.domain.schemas import (
    DeliveryResult,
    Envelope,
    NotificationChannelCreate,
    NotificationChannelOut,
    NotificationChannelUpdate,
    NotificationTestRequest,
    NotificationTestResult,
)
from app.domain.schemas import NotificationRule as NotificationRuleSchema
from app.domain.services.audit_service import record_audit
from app.domain.services.workspace_service import resolve_workspace_role
from app.events import EVENT_TYPES
from app.notify import NotificationDispatcher, SSRFError, resolve_and_validate_url
from app.notify.redaction import redact_mapping

workspace_router = APIRouter(
    prefix="/workspaces/{workspace_id}/notification-channels", tags=["notifications"]
)
router = APIRouter(prefix="/notification-channels", tags=["notifications"])

_WEBHOOK_TYPES = {
    NotificationChannelType.FEISHU,
    NotificationChannelType.DINGTALK,
    NotificationChannelType.WECOM,
    NotificationChannelType.SLACK,
    NotificationChannelType.WEBHOOK,
}
_PUBLIC_CONFIG_SECRET_KEYS = {"secret", "password", "token", "signing_secret", "api_key"}


def _public_config(config: dict[str, Any]) -> dict[str, Any]:
    filtered = {
        k: v for k, v in config.items() if str(k).lower() not in _PUBLIC_CONFIG_SECRET_KEYS
    }
    cleaned: dict[str, Any] = redact_mapping(filtered)
    return cleaned


def _rule_schema(rule: NotificationRuleRow) -> NotificationRuleSchema:
    return NotificationRuleSchema(
        event_types=list(rule.event_types or []),
        min_severity=rule.min_severity,
    )


def _channel_payload(
    channel: NotificationChannel, rules: list[NotificationRuleRow] | None = None
) -> dict[str, Any]:
    out = NotificationChannelOut.model_validate(
        {
            "id": channel.id,
            "workspace_id": channel.workspace_id,
            "name": channel.name,
            "channel_type": channel.channel_type,
            "config_json": _public_config(dict(channel.config_json or {})),
            "secret_vault_id": channel.secret_vault_id,
            "is_enabled": channel.is_enabled,
            "rules": [_rule_schema(row) for row in (rules or [])],
            "created_at": channel.created_at,
        }
    )
    payload: dict[str, Any] = out.model_dump(mode="json")
    return payload


async def _load_channel_rules(
    session: AsyncSession, channel_id: uuid.UUID
) -> list[NotificationRuleRow]:
    rows = (
        (
            await session.execute(
                select(NotificationRuleRow)
                .where(NotificationRuleRow.channel_id == channel_id)
                .order_by(
                    NotificationRuleRow.created_at.asc(), NotificationRuleRow.id.asc()
                )
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def _rules_by_channel(
    session: AsyncSession, channel_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[NotificationRuleRow]]:
    if not channel_ids:
        return {}
    rows = (
        (
            await session.execute(
                select(NotificationRuleRow)
                .where(NotificationRuleRow.channel_id.in_(channel_ids))
                .order_by(
                    NotificationRuleRow.created_at.asc(), NotificationRuleRow.id.asc()
                )
            )
        )
        .scalars()
        .all()
    )
    grouped: dict[uuid.UUID, list[NotificationRuleRow]] = {}
    for row in rows:
        grouped.setdefault(row.channel_id, []).append(row)
    return grouped


async def _validate_channel_config(
    channel_type: NotificationChannelType, config: dict[str, Any]
) -> None:
    if channel_type in _WEBHOOK_TYPES:
        url_key = "webhook_url" if channel_type is not NotificationChannelType.WEBHOOK else "url"
        raw_url = config.get(url_key) or (
            config.get("webhook_url") if channel_type is NotificationChannelType.WEBHOOK else None
        )
        if not isinstance(raw_url, str) or not raw_url.strip():
            raise BadRequestError(f"config_json.{url_key} is required for {channel_type.value}")
        try:
            await resolve_and_validate_url(raw_url.strip())
        except SSRFError as exc:
            raise BadRequestError(f"webhook URL rejected by SSRF policy: {exc}") from exc
    elif channel_type is NotificationChannelType.EMAIL:
        if not isinstance(config.get("host"), str) or not str(config.get("host")).strip():
            raise BadRequestError("config_json.host is required for EMAIL")
        if not isinstance(config.get("from_addr"), str) or not config.get("from_addr"):
            raise BadRequestError("config_json.from_addr is required for EMAIL")
        to_addrs = config.get("to_addrs")
        if not to_addrs:
            raise BadRequestError("config_json.to_addrs is required for EMAIL")
        port = config.get("port", 587)
        if not isinstance(port, int) or port not in {25, 465, 587, 2525}:
            raise BadRequestError("config_json.port must be one of 25, 465, 587, 2525")


def _validate_rules(rules: list[Any]) -> None:
    for rule in rules:
        for event_type in rule.event_types:
            if event_type not in EVENT_TYPES:
                raise BadRequestError(f"unknown notification event type: {event_type}")


@workspace_router.get(
    "", responses={200: {"model": Envelope[list[NotificationChannelOut]]}}
)
async def list_notification_channels(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_READ)),
) -> dict[str, Any]:
    del workspace_id
    rows = (
        (
            await ctx.session.execute(
                select(NotificationChannel)
                .where(
                    NotificationChannel.workspace_id == ctx.workspace_id,
                    NotificationChannel.deleted_at.is_(None),
                )
                .order_by(NotificationChannel.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    rules_by_channel = await _rules_by_channel(
        ctx.session, [row.id for row in rows]
    )
    return envelope(
        [_channel_payload(row, rules_by_channel.get(row.id, [])) for row in rows],
        get_request_id(request),
    )


@workspace_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[NotificationChannelOut]}},
)
async def create_notification_channel(
    workspace_id: uuid.UUID,
    payload: NotificationChannelCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission(Permission.WORKSPACE_UPDATE)),
) -> dict[str, Any]:
    del workspace_id
    config = dict(payload.config_json)
    await _validate_channel_config(payload.channel_type, config)
    _validate_rules(payload.rules)
    if payload.secret_vault_id is not None:
        secret_exists = await ctx.session.scalar(
            select(SecretVault.id).where(
                SecretVault.id == payload.secret_vault_id,
                SecretVault.workspace_id == ctx.workspace_id,
            )
        )
        if secret_exists is None:
            raise BadRequestError("secret_vault_id does not reference a secret in this workspace")
    channel = NotificationChannel(
        workspace_id=ctx.workspace_id,
        name=payload.name.strip(),
        channel_type=payload.channel_type,
        config_json=config,
        secret_vault_id=payload.secret_vault_id,
        is_enabled=payload.is_enabled,
    )
    ctx.session.add(channel)
    await ctx.session.flush()
    rule_rows: list[NotificationRuleRow] = []
    for rule in payload.rules:
        row = NotificationRuleRow(
            workspace_id=ctx.workspace_id,
            channel_id=channel.id,
            event_types=list(rule.event_types),
            min_severity=rule.min_severity,
        )
        ctx.session.add(row)
        rule_rows.append(row)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="notification_channel.created",
        resource_type="notification_channel",
        resource_id=str(channel.id),
        after={
            "name": channel.name,
            "channel_type": channel.channel_type.value,
            "config_keys": sorted(config.keys()),
            "rule_count": len(payload.rules),
        },
    )
    return envelope(_channel_payload(channel, rule_rows), get_request_id(request))


async def _authorize_channel(
    session: AsyncSession,
    current_user: CurrentUser,
    channel_id: uuid.UUID,
    permission: Permission,
) -> tuple[NotificationChannel, Role]:
    channel = await session.scalar(
        select(NotificationChannel).where(
            NotificationChannel.id == channel_id,
            NotificationChannel.deleted_at.is_(None),
        )
    )
    if channel is None:
        raise NotFoundError("Notification channel not found")
    role = await resolve_workspace_role(session, current_user, channel.workspace_id)
    if role is None:
        raise NotFoundError("Notification channel not found")
    if not has_permission(role, permission):
        raise ForbiddenError(
            f"Role {role.value} is not allowed to perform '{permission.value}'"
        )
    return channel, role


@router.patch(
    "/{channel_id}", responses={200: {"model": Envelope[NotificationChannelOut]}}
)
async def update_notification_channel(
    channel_id: uuid.UUID,
    payload: NotificationChannelUpdate,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    channel, _role = await _authorize_channel(
        session, current_user, channel_id, Permission.WORKSPACE_UPDATE
    )
    if payload.config_json is not None:
        # Merge so redacted secret keys (signing secrets etc.) survive a config edit.
        merged_config = {
            **dict(channel.config_json or {}),
            **dict(payload.config_json),
        }
        await _validate_channel_config(channel.channel_type, merged_config)
        channel.config_json = merged_config
    if payload.name is not None:
        channel.name = payload.name.strip()
    if payload.is_enabled is not None:
        channel.is_enabled = payload.is_enabled
    if payload.secret_vault_id is not None:
        channel.secret_vault_id = payload.secret_vault_id
    if payload.rules is not None:
        _validate_rules(payload.rules)
        await session.execute(
            delete(NotificationRuleRow).where(
                NotificationRuleRow.channel_id == channel.id
            )
        )
        for rule in payload.rules:
            session.add(
                NotificationRuleRow(
                    workspace_id=channel.workspace_id,
                    channel_id=channel.id,
                    event_types=list(rule.event_types),
                    min_severity=rule.min_severity,
                )
            )
    await session.flush()
    await session.refresh(channel)
    rule_rows = await _load_channel_rules(session, channel.id)
    await record_audit(
        session,
        workspace_id=channel.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="notification_channel.updated",
        resource_type="notification_channel",
        resource_id=str(channel.id),
        after={
            "name": channel.name,
            "is_enabled": channel.is_enabled,
            "rule_count": len(rule_rows),
            "rules_updated": payload.rules is not None,
        },
    )
    return envelope(_channel_payload(channel, rule_rows), get_request_id(request))


@router.delete("/{channel_id}")
async def delete_notification_channel(
    channel_id: uuid.UUID,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    channel, _role = await _authorize_channel(
        session, current_user, channel_id, Permission.WORKSPACE_UPDATE
    )
    channel.deleted_at = datetime.now(UTC)
    channel.is_enabled = False
    await session.flush()
    await record_audit(
        session,
        workspace_id=channel.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="notification_channel.deleted",
        resource_type="notification_channel",
        resource_id=str(channel.id),
        after={"name": channel.name},
    )
    return envelope({"id": str(channel.id), "deleted": True}, get_request_id(request))


async def _resolve_channel_secrets(
    session: AsyncSession, channel: NotificationChannel
) -> tuple[dict[str, Any], list[str]]:
    config = dict(channel.config_json or {})
    secrets: list[str] = []
    for key in ("secret", "password", "token", "signing_secret"):
        value = config.get(key)
        if isinstance(value, str) and len(value) >= 4:
            secrets.append(value)
    if channel.secret_vault_id is not None:
        row = await session.get(SecretVault, channel.secret_vault_id)
        if row is not None:
            cipher = get_vault_cipher(get_settings().vault_master_key)
            try:
                decoded = json.loads(cipher.decrypt(row.encrypted_payload))
            except Exception as exc:
                raise BadRequestError(f"failed to decrypt channel secret: {exc}") from exc
            if isinstance(decoded, dict):
                for key in ("secret", "password", "token", "signing_secret"):
                    value = decoded.get(key)
                    if isinstance(value, str) and value:
                        secrets.append(value)
                        config.setdefault(key, value)
            elif isinstance(decoded, str) and decoded:
                secrets.append(decoded)
                config.setdefault("secret", decoded)
    return config, secrets


@router.post(
    "/{channel_id}/test", responses={200: {"model": Envelope[NotificationTestResult]}}
)
async def test_notification_channel(
    channel_id: uuid.UUID,
    payload: NotificationTestRequest,
    request: Request,
    current_user: CurrentUser,
    session: DbSession,
) -> dict[str, Any]:
    channel, _role = await _authorize_channel(
        session, current_user, channel_id, Permission.WORKSPACE_UPDATE
    )
    config, secrets = await _resolve_channel_secrets(session, channel)
    dispatcher = NotificationDispatcher(
        timeout=get_settings().notification_timeout_seconds
    )
    text = f"{payload.title}\n{payload.body}"
    result = await dispatcher.send(
        channel_type=channel.channel_type,
        config=config,
        text=text,
        payload={"event_type": "notification.test", "channel": channel.name},
        secrets=secrets,
    )
    out = NotificationTestResult(
        ok=result.ok,
        results=[
            DeliveryResult(
                ok=result.ok,
                provider=result.provider,
                status_code=result.status_code,
                error=result.error,
            )
        ],
    )
    await record_audit(
        session,
        workspace_id=channel.workspace_id,
        actor_user_id=current_user.id,
        actor_ip=get_client_ip(request),
        action="notification_channel.tested",
        resource_type="notification_channel",
        resource_id=str(channel.id),
        after={"ok": result.ok, "provider": result.provider},
    )
    return envelope(out.model_dump(mode="json"), get_request_id(request))
