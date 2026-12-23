"""Append-only audit logging with snapshot redaction."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models.audit import AuditLog
from app.notify.redaction import redact_text

_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "apikey",
    "api_key",
    "private_key",
    "credential",
    "authorization",
    "cookie",
    "payload",
)
_REDACTED = "***"


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def redact_snapshot(value: Any) -> Any:
    """Recursively mask sensitive keys before persisting to audit_logs."""
    if isinstance(value, dict):
        return {
            str(key): _REDACTED if _is_sensitive_key(str(key)) else redact_snapshot(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_snapshot(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


async def record_audit(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    actor_ip: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    """Insert an immutable audit row inside the caller's transaction."""
    entry = AuditLog(
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        actor_ip=actor_ip,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        before_snapshot=redact_snapshot(before) if before is not None else None,
        after_snapshot=redact_snapshot(after) if after is not None else None,
    )
    session.add(entry)
    await session.flush()
    return entry
