"""Integration tests: Secret Vault encryption, reveal and isolation."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models.audit import AuditLog
from app.domain.models.identity import SecretVault
from tests.helpers import (
    bearer,
    create_user_and_join,
    create_workspace,
    problem,
    register,
)


@pytest_asyncio.fixture()
async def vault_env(client: AsyncClient) -> SimpleNamespace:
    _, _ = await register(client, "root@example.com")
    owner_token, owner_user = await register(client, "owner@example.com")
    workspace = await create_workspace(client, owner_token, "Vault Workspace")
    ws_id = workspace["id"]
    operator_token, operator_user = await create_user_and_join(
        client, owner_token, ws_id, "operator@example.com", "REDTEAM_OPERATOR"
    )
    auditor_token, auditor_user = await create_user_and_join(
        client, owner_token, ws_id, "auditor@example.com", "SECURITY_AUDITOR"
    )
    other_token, other_user = await register(client, "other@example.com")
    await create_workspace(client, other_token, "Other Workspace")

    return SimpleNamespace(
        ws_id=ws_id,
        owner_token=owner_token,
        owner_user=owner_user,
        operator_token=operator_token,
        operator_user=operator_user,
        auditor_token=auditor_token,
        auditor_user=auditor_user,
        other_token=other_token,
        other_user=other_user,
    )


async def _create_secret(
    client: AsyncClient,
    token: str,
    ws_id: str,
    payload: dict[str, Any],
    *,
    name: str = "prod-llm-key",
) -> Any:
    return await client.post(
        f"/api/v1/workspaces/{ws_id}/secrets",
        json={
            "name": name,
            "secret_type": "LLM_KEY",
            "payload": payload,
            "metadata": {"provider": "openai"},
        },
        headers=bearer(token),
    )


# ---------------------------------------------------------------------------


# Secret Vault
# ---------------------------------------------------------------------------
async def test_vault_encrypts_at_rest_and_reveal_is_audited(
    client: AsyncClient, vault_env: SimpleNamespace, db_session: AsyncSession
) -> None:
    plaintext_secret = "sk-live-super-secret-123"
    created = await _create_secret(
        client,
        vault_env.owner_token,
        vault_env.ws_id,
        {"api_key": plaintext_secret, "note": "中文备注"},
    )
    assert created.status_code == 201, created.text
    assert plaintext_secret not in created.text
    data = created.json()["data"]
    assert set(data) == {
        "id",
        "name",
        "secret_type",
        "metadata",
        "created_at",
        "updated_at",
    }
    assert data["metadata"] == {"provider": "openai"}

    row = await db_session.get(SecretVault, uuid.UUID(data["id"]))
    assert row is not None
    assert row.encrypted_payload.startswith("enc:v1:")
    assert plaintext_secret not in row.encrypted_payload
    assert "中文备注" not in row.encrypted_payload

    # Same payload must produce a different ciphertext (fresh nonce).
    second = await _create_secret(
        client,
        vault_env.owner_token,
        vault_env.ws_id,
        {"api_key": plaintext_secret},
        name="copy-key",
    )
    assert second.status_code == 201
    row_two = await db_session.get(SecretVault, uuid.UUID(second.json()["data"]["id"]))
    assert row_two is not None
    assert row_two.encrypted_payload != row.encrypted_payload

    revealed = await client.post(
        f"/api/v1/workspaces/{vault_env.ws_id}/secrets/{data['id']}/reveal",
        headers=bearer(vault_env.owner_token),
    )
    assert revealed.status_code == 200
    assert revealed.json()["data"]["payload"] == {
        "api_key": plaintext_secret,
        "note": "中文备注",
    }

    audit_rows = (
        await db_session.execute(
            select(AuditLog)
            .where(AuditLog.workspace_id == vault_env.ws_id)
            .order_by(AuditLog.id.asc())
        )
    ).scalars().all()
    actions = [entry.action for entry in audit_rows]
    assert actions.count("vault.secret.created") == 2
    assert actions.count("vault.secret.revealed") == 1
    serialized = " ".join(
        str(entry.before_snapshot) + str(entry.after_snapshot) for entry in audit_rows
    )
    assert plaintext_secret not in serialized


async def test_vault_list_get_delete_and_payload_limit(
    client: AsyncClient, vault_env: SimpleNamespace
) -> None:
    oversized = await _create_secret(
        client,
        vault_env.owner_token,
        vault_env.ws_id,
        {"blob": "x" * 70_000},
        name="too-big",
    )
    assert oversized.status_code == 422
    assert problem(oversized)["code"] == "unprocessable"

    created = await _create_secret(
        client, vault_env.owner_token, vault_env.ws_id, {"token": "abc"}
    )
    secret_id = created.json()["data"]["id"]
    base = f"/api/v1/workspaces/{vault_env.ws_id}/secrets"

    listing = await client.get(base, headers=bearer(vault_env.owner_token))
    assert listing.status_code == 200
    assert listing.json()["meta"]["pagination"]["total"] == 1
    item = listing.json()["data"][0]
    assert set(item) == {"id", "name", "secret_type", "metadata", "created_at", "updated_at"}

    fetched = await client.get(f"{base}/{secret_id}", headers=bearer(vault_env.owner_token))
    assert fetched.status_code == 200
    assert "payload" not in fetched.json()["data"]

    deleted = await client.delete(
        f"{base}/{secret_id}", headers=bearer(vault_env.owner_token)
    )
    assert deleted.status_code == 200
    assert deleted.json()["data"] == {"id": secret_id, "deleted": True}

    for method, path in (
        ("GET", f"{base}/{secret_id}"),
        ("POST", f"{base}/{secret_id}/reveal"),
        ("DELETE", f"{base}/{secret_id}"),
    ):
        resp = await client.request(method, path, headers=bearer(vault_env.owner_token))
        assert resp.status_code == 404, (method, path, resp.text)

    after = await client.get(base, headers=bearer(vault_env.owner_token))
    assert after.json()["data"] == []


async def test_vault_tenant_and_role_isolation(
    client: AsyncClient, vault_env: SimpleNamespace
) -> None:
    created = await _create_secret(
        client, vault_env.owner_token, vault_env.ws_id, {"api_key": "secret-value"}
    )
    secret_id = created.json()["data"]["id"]
    base = f"/api/v1/workspaces/{vault_env.ws_id}/secrets"

    # Operator and auditor have no vault permission (403), even to read metadata.
    for role in ("operator", "auditor"):
        token = getattr(vault_env, f"{role}_token")
        assert (await client.get(base, headers=bearer(token))).status_code == 403
        assert (
            await client.get(f"{base}/{secret_id}", headers=bearer(token))
        ).status_code == 403
        assert (
            await client.post(f"{base}/{secret_id}/reveal", headers=bearer(token))
        ).status_code == 403

    # Owner of another workspace sees nothing (404 hides workspace existence).
    other = vault_env.other_token
    assert (await client.get(base, headers=bearer(other))).status_code == 404
    assert (
        await client.get(f"{base}/{secret_id}", headers=bearer(other))
    ).status_code == 404
    assert (
        await client.post(f"{base}/{secret_id}/reveal", headers=bearer(other))
    ).status_code == 404
    assert (
        await client.delete(f"{base}/{secret_id}", headers=bearer(other))
    ).status_code == 404
    assert (
        await _create_secret(client, other, vault_env.ws_id, {"api_key": "x"})
    ).status_code == 404


# ---------------------------------------------------------------------------
