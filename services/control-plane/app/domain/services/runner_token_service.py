"""Bootstrap token issuance for runner enrollment (hash-only persistence)."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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


AUTO_BOOTSTRAP_TOKEN_TTL_DAYS = 3650


async def ensure_auto_bootstrap_token(
    session_factory: async_sessionmaker[AsyncSession],
    token: str,
    *,
    preset_labels: dict[str, Any] | None = None,
) -> bool:
    """Keep a configured bootstrap secret active for automated runner enrollment.

    Used by single-host / Compose deployments where the runner container and
    control plane share an operator-provided secret (``RUNNER_AUTO_BOOTSTRAP_TOKEN``).
    The plaintext is never stored; the token stays reusable and refreshes its
    expiry on every start so recreated runner containers can re-enroll.
    """
    cleaned = token.strip()
    if not cleaned:
        return False
    labels = dict(preset_labels) if preset_labels is not None else {"auto": "true"}
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=AUTO_BOOTSTRAP_TOKEN_TTL_DAYS)
    async with session_factory() as session:
        insert_stmt = pg_insert(RunnerBootstrapToken).values(
            workspace_id=None,
            token_hash=hash_bootstrap_token(cleaned),
            preset_labels=labels,
            expires_at=expires_at,
            used_at=None,
            created_by_user_id=None,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=[RunnerBootstrapToken.token_hash],
            set_={
                "used_at": None,
                "expires_at": expires_at,
                "preset_labels": insert_stmt.excluded.preset_labels,
            },
        )
        await session.execute(stmt)
        await session.commit()
    return True
