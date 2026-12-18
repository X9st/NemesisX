"""Tenant-scoped repositories for Milestone 1 resources."""

from __future__ import annotations

from app.domain.models.asset import Asset
from app.domain.models.identity import SecretVault
from app.infra.repositories.base import TenantRepository


class AssetRepository(TenantRepository[Asset]):
    """Asset access always scoped to one workspace."""

    model = Asset


class SecretVaultRepository(TenantRepository[SecretVault]):
    """Secret vault access always scoped to one workspace."""

    model = SecretVault


__all__ = ["AssetRepository", "SecretVaultRepository", "TenantRepository"]
