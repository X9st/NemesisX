"""Integration tests: tenant-scoped repositories enforce workspace_id."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import AssetSource, AssetType, SecretType
from app.domain.models.asset import Asset
from app.domain.models.identity import SecretVault, User, Workspace
from app.infra.repositories import AssetRepository, SecretVaultRepository
from app.infra.repositories.base import TenantScopeViolation


async def _seed_two_workspaces(
    session: AsyncSession,
) -> tuple[Workspace, Workspace, Asset, Asset, SecretVault, SecretVault]:
    user = User(
        email="repo-user@example.com",
        password_hash="not-used",
        display_name="Repo User",
    )
    ws_a = Workspace(slug="repo-a", name="Repo A")
    ws_b = Workspace(slug="repo-b", name="Repo B")
    session.add_all([user, ws_a, ws_b])
    await session.flush()

    asset_a = Asset(
        workspace_id=ws_a.id,
        asset_type=AssetType.WEB_APP,
        identifier="https://a.example.com",
        normalized_host="a.example.com",
        source=AssetSource.MANUAL,
        tech_stack=["nginx"],
        tags=["prod"],
        custom_attrs={},
        risk_score=5.0,
    )
    asset_b = Asset(
        workspace_id=ws_b.id,
        asset_type=AssetType.WEB_APP,
        identifier="https://b.example.com",
        normalized_host="b.example.com",
        source=AssetSource.MANUAL,
        tech_stack=["nginx"],
        tags=["prod"],
        custom_attrs={},
        risk_score=5.0,
    )
    secret_a = SecretVault(
        workspace_id=ws_a.id,
        name="a-secret",
        secret_type=SecretType.LLM_KEY,
        encrypted_payload="enc:v1:a",
        meta={},
    )
    secret_b = SecretVault(
        workspace_id=ws_b.id,
        name="b-secret",
        secret_type=SecretType.LLM_KEY,
        encrypted_payload="enc:v1:b",
        meta={},
    )
    session.add_all([asset_a, asset_b, secret_a, secret_b])
    await session.flush()
    return ws_a, ws_b, asset_a, asset_b, secret_a, secret_b


async def test_asset_repository_filters_by_workspace(
    db_session: AsyncSession,
) -> None:
    ws_a, ws_b, asset_a, asset_b, _, _ = await _seed_two_workspaces(db_session)

    repo_a = AssetRepository(db_session, ws_a.id)
    repo_b = AssetRepository(db_session, ws_b.id)

    assert (await repo_a.list()) == [asset_a]
    assert (await repo_b.list()) == [asset_b]
    assert await repo_a.count() == 1
    assert (await repo_a.get(asset_a.id)) is not None
    assert (await repo_a.get(asset_b.id)) is None
    assert (await repo_b.get(asset_a.id)) is None

    with pytest.raises(TenantScopeViolation):
        repo_a.add(asset_b)

    # Soft-deleted rows disappear from every scoped query.
    asset_a.deleted_at = datetime.now(UTC)
    await db_session.flush()
    assert (await repo_a.list()) == []
    assert await repo_a.count() == 0
    assert (await repo_a.get(asset_a.id)) is None


async def test_secret_repository_filters_by_workspace(
    db_session: AsyncSession,
) -> None:
    ws_a, ws_b, _, _, secret_a, secret_b = await _seed_two_workspaces(db_session)

    repo_a = SecretVaultRepository(db_session, ws_a.id)
    repo_b = SecretVaultRepository(db_session, ws_b.id)

    assert (await repo_a.list()) == [secret_a]
    assert (await repo_a.get(secret_b.id)) is None
    assert (await repo_b.get(secret_a.id)) is None
    assert await repo_a.count() == 1

    with pytest.raises(TenantScopeViolation):
        repo_a.add(secret_b)
