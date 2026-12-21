"""Engagement-scoped replay request fingerprints (concurrency-safe dedupe)."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models.request_fingerprint import EngagementRequestFingerprint


@dataclass(slots=True)
class FingerprintClaim:
    claimed: bool
    record_id: uuid.UUID | None = None
    existing_branch: str | None = None
    existing_checkpoint_id: uuid.UUID | None = None
    existing_hint: str | None = None


def fingerprint_digest(request_key: str) -> str:
    return hashlib.sha256(request_key.encode("utf-8")).hexdigest()


async def claim_request_fingerprint(
    session: AsyncSession,
    *,
    engagement_id: uuid.UUID,
    request_key: str,
    branch_name: str,
    method: str,
    url: str,
) -> FingerprintClaim:
    """Atomically reserve a request fingerprint; return existing pointer on conflict."""
    digest = fingerprint_digest(request_key)
    statement = (
        pg_insert(EngagementRequestFingerprint)
        .values(
            engagement_id=engagement_id,
            fingerprint=digest,
            request_key=request_key[:4000],
            branch_name=branch_name[:120],
            method=method[:16],
            url=url[:2048],
        )
        .on_conflict_do_nothing(index_elements=["engagement_id", "fingerprint"])
        .returning(EngagementRequestFingerprint.id)
    )
    inserted = (await session.execute(statement)).scalar_one_or_none()
    if inserted is not None:
        return FingerprintClaim(claimed=True, record_id=inserted)
    existing = await session.scalar(
        select(EngagementRequestFingerprint).where(
            EngagementRequestFingerprint.engagement_id == engagement_id,
            EngagementRequestFingerprint.fingerprint == digest,
        )
    )
    if existing is None:
        return FingerprintClaim(claimed=True)
    return FingerprintClaim(
        claimed=False,
        existing_branch=existing.branch_name,
        existing_checkpoint_id=existing.checkpoint_node_id,
        existing_hint=existing.hint,
    )


async def update_fingerprint_hint(
    session: AsyncSession,
    record_id: uuid.UUID | None,
    *,
    checkpoint_node_id: uuid.UUID | None = None,
    hint: str | None = None,
) -> None:
    if record_id is None:
        return
    values: dict[str, object] = {}
    if checkpoint_node_id is not None:
        values["checkpoint_node_id"] = checkpoint_node_id
    if hint:
        values["hint"] = hint[:1200]
    if not values:
        return
    await session.execute(
        update(EngagementRequestFingerprint)
        .where(EngagementRequestFingerprint.id == record_id)
        .values(**values)
    )
