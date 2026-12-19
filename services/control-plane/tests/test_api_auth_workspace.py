"""Integration tests: auth, workspace CRUD, tenant isolation and audit logs."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models.audit import AuditLog
from tests.helpers import (
    DEFAULT_PASSWORD,
    bearer,
    create_workspace,
    problem,
    register,
)


async def test_healthz_and_meta_carry_request_id(client: AsyncClient) -> None:
    health = await client.get("/healthz", headers={"X-Request-ID": "req-abc-123"})
    assert health.status_code == 200
    assert health.headers["x-request-id"] == "req-abc-123"

    meta = await client.get("/api/v1/meta")
    assert meta.status_code == 200
    body = meta.json()
    assert set(body) == {"data", "meta"}
    assert body["meta"]["request_id"] == meta.headers["x-request-id"]


async def test_first_registered_user_is_system_admin(client: AsyncClient) -> None:
    first_token, first_user = await register(client, "admin@example.com")
    second_token, second_user = await register(client, "bob@example.com")

    assert first_user["is_system_admin"] is True
    assert second_user["is_system_admin"] is False
    assert first_user["email"] == "admin@example.com"

    me = await client.get("/api/v1/auth/me", headers=bearer(second_token))
    assert me.status_code == 200
    assert me.json()["data"]["id"] == second_user["id"]
    assert first_token


async def test_register_duplicate_email_is_case_insensitive(
    client: AsyncClient,
) -> None:
    await register(client, "admin@example.com")
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "ADMIN@example.com",
            "password": "AnotherPass!123",
            "display_name": "Dup",
        },
    )
    assert resp.status_code == 409
    body = problem(resp)
    assert body["code"] == "conflict"


async def test_register_validation_problem_details(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "short", "display_name": ""},
    )
    assert resp.status_code == 422
    body = problem(resp)
    assert body["code"] == "validation_error"
    assert isinstance(body["errors"], list) and len(body["errors"]) >= 2


async def test_login_success_and_failure(client: AsyncClient) -> None:
    await register(client, "admin@example.com")

    ok = await client.post(
        "/api/v1/auth/login",
        json={"email": "ADMIN@example.com", "password": DEFAULT_PASSWORD},
    )
    assert ok.status_code == 200
    data = ok.json()["data"]
    assert data["token_type"] == "bearer"
    assert data["access_token"]
    assert data["expires_in"] == 86400
    assert data["user"]["last_login_at"] is not None

    wrong = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "wrong-password"},
    )
    assert wrong.status_code == 401
    assert problem(wrong)["code"] == "unauthorized"

    unknown = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": DEFAULT_PASSWORD},
    )
    assert unknown.status_code == 401
    # Same detail for both cases: no account enumeration.
    assert problem(unknown)["detail"] == problem(wrong)["detail"]


async def test_me_requires_valid_bearer_token(client: AsyncClient) -> None:
    token, _ = await register(client, "admin@example.com")

    missing = await client.get("/api/v1/auth/me")
    assert missing.status_code == 401
    assert missing.headers.get("www-authenticate") == "Bearer"
    assert problem(missing)["code"] == "unauthorized"

    garbage = await client.get("/api/v1/auth/me", headers=bearer("not.a.jwt"))
    assert garbage.status_code == 401

    tampered = await client.get("/api/v1/auth/me", headers=bearer(token + "x"))
    assert tampered.status_code == 401


async def test_workspace_crud_and_tenant_isolation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token, _ = await register(client, "admin@example.com")
    alice_token, _ = await register(client, "alice@example.com")
    bob_token, _ = await register(client, "bob@example.com")

    alpha = await create_workspace(client, alice_token, "Alpha Security")
    assert alpha["slug"] == "alpha-security"
    assert alpha["role"] == "WORKSPACE_OWNER"

    beta = await create_workspace(client, bob_token, "Beta Corp")
    assert beta["role"] == "WORKSPACE_OWNER"

    # List only contains workspaces visible to the caller.
    alice_list = await client.get("/api/v1/workspaces", headers=bearer(alice_token))
    assert [item["id"] for item in alice_list.json()["data"]] == [alpha["id"]]

    bob_list = await client.get("/api/v1/workspaces", headers=bearer(bob_token))
    assert [item["id"] for item in bob_list.json()["data"]] == [beta["id"]]

    # System admin sees every workspace.
    admin_list = await client.get("/api/v1/workspaces", headers=bearer(admin_token))
    listed = {item["id"]: item["role"] for item in admin_list.json()["data"]}
    assert listed == {alpha["id"]: "SYSTEM_ADMIN", beta["id"]: "SYSTEM_ADMIN"}

    # Cross-tenant access is hidden (404) rather than leaked (403).
    for method, suffix in (
        ("GET", ""),
        ("PATCH", ""),
        ("DELETE", ""),
        ("GET", "/members"),
        ("GET", f"/assets/{uuid.uuid4()}"),
        ("GET", "/audit-logs"),
    ):
        kwargs: dict[str, Any] = {"headers": bearer(bob_token)}
        if method == "PATCH":
            kwargs["json"] = {"name": "Hijacked"}
        resp = await client.request(
            method, f"/api/v1/workspaces/{alpha['id']}{suffix}", **kwargs
        )
        assert resp.status_code == 404, (method, suffix, resp.text)
        assert problem(resp)["code"] == "not_found"

    # System admin may read any workspace.
    admin_read = await client.get(
        f"/api/v1/workspaces/{beta['id']}", headers=bearer(admin_token)
    )
    assert admin_read.status_code == 200
    assert admin_read.json()["data"]["role"] == "SYSTEM_ADMIN"

    # Owner updates workspace; duplicate explicit slug conflicts.
    updated = await client.patch(
        f"/api/v1/workspaces/{alpha['id']}",
        json={"name": "Alpha Sec", "quota_config": {"max_concurrent_engagements": 3}},
        headers=bearer(alice_token),
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["name"] == "Alpha Sec"
    assert updated.json()["data"]["quota_config"] == {"max_concurrent_engagements": 3}

    conflict = await client.post(
        "/api/v1/workspaces",
        json={"name": "Duplicate", "slug": "alpha-security"},
        headers=bearer(bob_token),
    )
    assert conflict.status_code == 409
    assert problem(conflict)["code"] == "conflict"

    # Audit trail is readable by the owner and records the mutations.
    audit_resp = await client.get(
        f"/api/v1/workspaces/{alpha['id']}/audit-logs", headers=bearer(alice_token)
    )
    assert audit_resp.status_code == 200
    actions = [item["action"] for item in audit_resp.json()["data"]]
    assert actions[0] == "workspace.updated"
    assert "workspace.created" in actions
    assert audit_resp.json()["meta"]["pagination"]["total"] == len(actions)

    # Soft delete hides the workspace everywhere (requires typed-name confirmation
    # and at least one other workspace must remain for the owner).
    backup = await create_workspace(client, alice_token, "Alpha Backup")
    wrong_confirm = await client.delete(
        f"/api/v1/workspaces/{alpha['id']}",
        params={"confirm_name": "Wrong Name"},
        headers=bearer(alice_token),
    )
    assert wrong_confirm.status_code == 400
    assert problem(wrong_confirm)["code"] == "bad_request"
    deleted = await client.delete(
        f"/api/v1/workspaces/{alpha['id']}",
        params={"confirm_name": "Alpha Sec"},
        headers=bearer(alice_token),
    )
    assert deleted.status_code == 200
    assert deleted.json()["data"] == {"id": alpha["id"], "deleted": True}

    after_delete = await client.get(
        f"/api/v1/workspaces/{alpha['id']}", headers=bearer(alice_token)
    )
    assert after_delete.status_code == 404
    alice_list_after = await client.get(
        "/api/v1/workspaces", headers=bearer(alice_token)
    )
    assert [item["id"] for item in alice_list_after.json()["data"]] == [backup["id"]]

    rows = (
        await db_session.execute(
            select(AuditLog.action).where(AuditLog.workspace_id == alpha["id"])
        )
    ).scalars().all()
    assert "workspace.deleted" in rows
    assert rows.count("workspace.updated") == 1


async def test_workspace_creation_requires_auth_and_valid_body(
    client: AsyncClient,
) -> None:
    unauth = await client.post("/api/v1/workspaces", json={"name": "NoAuth"})
    assert unauth.status_code == 401

    token, _ = await register(client, "admin@example.com")
    invalid = await client.post(
        "/api/v1/workspaces",
        json={"name": "", "slug": "Bad Slug!"},
        headers=bearer(token),
    )
    assert invalid.status_code == 422
    body = problem(invalid)
    assert body["code"] == "validation_error"
    assert {tuple(err["loc"]) for err in body["errors"]} >= {
        ("body", "name"),
        ("body", "slug"),
    }


async def test_audit_logs_are_append_only_at_database_level(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    token, _ = await register(client, "admin@example.com")
    workspace = await create_workspace(client, token, "Audit WS")

    with pytest.raises(DBAPIError) as update_error:
        await db_session.execute(
            text("UPDATE audit_logs SET action = 'tampered' WHERE workspace_id = :wid"),
            {"wid": workspace["id"]},
        )
    assert "append-only" in str(update_error.value)
    await db_session.rollback()

    with pytest.raises(DBAPIError) as delete_error:
        await db_session.execute(
            text("DELETE FROM audit_logs WHERE workspace_id = :wid"), {"wid": workspace["id"]}
        )
    assert "append-only" in str(delete_error.value)
    await db_session.rollback()

    remaining = (
        await db_session.execute(
            select(AuditLog.action).where(AuditLog.workspace_id == workspace["id"])
        )
    ).scalars().all()
    assert list(remaining) == ["workspace.created"]
