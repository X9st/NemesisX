"""Bootstrap token issuance for runner enrollment (hash-only persistence)."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models.infra import RunnerBootstrapToken


def hash_bootstrap_token(token: str) -> str:
    """SHA-256 hex digest stored in runner_bootstrap_tokens.token_hash."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def create_bootstrap_token(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID | None = None,
    ttl_minutes: int = 30,
    preset_labels: dict[str, Any] | None = None,
    created_by_user_id: uuid.UUID | None = None,
) -> tuple[str, RunnerBootstrapToken]:
    """Generate a one-time bootstrap token and persist only its hash."""
    plaintext = secrets.token_urlsafe(32)
    row = RunnerBootstrapToken(
        workspace_id=workspace_id,
        token_hash=hash_bootstrap_token(plaintext),
        preset_labels=dict(preset_labels or {}),
        expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
        created_by_user_id=created_by_user_id,
    )
    session.add(row)
    await session.flush()
    return plaintext, row
