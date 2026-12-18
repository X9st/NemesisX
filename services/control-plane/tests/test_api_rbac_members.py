"""Integration tests: RBAC permission matrix, member lifecycle and audit."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models.audit import AuditLog
from tests.helpers import (
    add_member,
    bearer,
    create_user_and_join,
    create_workspace,
    problem,
    register,
)


@pytest_asyncio.fixture()
async def rbac_env(client: AsyncClient) -> SimpleNamespace:
    """Workspace with owner / operator / auditor plus a system admin."""
    admin_token, admin_user = await register(client, "root@example.com")
    owner_token, owner_user = await register(client, "owner@example.com")
    workspace = await create_workspace(client, owner_token, "RBAC Workspace")
    ws_id = workspace["id"]
    operator_token, operator_user = await create_user_and_join(
        client, owner_token, ws_id, "operator@example.com", "REDTEAM_OPERATOR"
    )
    auditor_token, auditor_user = await create_user_and_join(
        client, owner_token, ws_id, "auditor@example.com", "SECURITY_AUDITOR"
    )
    return SimpleNamespace(
        ws_id=ws_id,
        admin_token=admin_token,
        admin_user=admin_user,
        owner_token=owner_token,
        owner_user=owner_user,
        operator_token=operator_token,
        operator_user=operator_user,
        auditor_token=auditor_token,
        auditor_user=auditor_user,
    )


async def _request(
    client: AsyncClient, method: str, url: str, token: str, body: dict[str, Any] | None = None
) -> Any:
    return await client.request(method, url, headers=bearer(token), json=body)


@pytest.mark.parametrize(
    ("method", "suffix", "body", "expected"),
    [
        ("PATCH", "", {"name": "RBAC Workspace"}, {"owner": 200, "operator": 403, "auditor": 403}),
        ("GET", "", None, {"owner": 200, "operator": 200, "auditor": 200}),
        ("GET", "/members", None, {"owner": 200, "operator": 200, "auditor": 200}),
        ("GET", "/audit-logs", None, {"owner": 200, "operator": 403, "auditor": 200}),
        (
            "POST",
            "/assets/query",
            {"query": "risk >= 0"},
            {"owner": 200, "operator": 200, "auditor": 200},
        ),
        ("GET", "/secrets", None, {"owner": 200, "operator": 403, "auditor": 403}),
        (
            "POST",
            "/secrets",
            {"name": "k", "secret_type": "LLM_KEY", "payload": {"value": "v"}},
            {"owner": 201, "operator": 403, "auditor": 403},
        ),
        (
            "POST",
            "/assets",
            {"asset_type": "WEB_APP", "identifier": "https://rbac.example.com"},
            {"owner": 201, "operator": 201, "auditor": 403},
        ),
    ],
)
async def test_role_permission_matrix(
    client: AsyncClient,
    rbac_env: SimpleNamespace,
    method: str,
    suffix: str,
    body: dict[str, Any] | None,
    expected: dict[str, int],
) -> None:
    url = f"/api/v1/workspaces/{rbac_env.ws_id}{suffix}"
    for role in ("owner", "operator", "auditor"):
        token = getattr(rbac_env, f"{role}_token")
        call_body = dict(body) if body is not None else None
        if call_body is not None and suffix == "/assets":
            call_body["identifier"] = f"https://{role}.rbac.example.com"
        resp = await _request(client, method, url, token, call_body)
        assert resp.status_code == expected[role], (role, method, suffix, resp.text)
        if expected[role] == 403:
            assert problem(resp)["code"] == "forbidden"


async def test_only_owner_can_manage_members(
    client: AsyncClient, rbac_env: SimpleNamespace
) -> None:
    new_token, new_user = await register(client, "newbie@example.com")
    url = f"/api/v1/workspaces/{rbac_env.ws_id}/members"
    add_body = {"email": "newbie@example.com", "role": "REDTEAM_OPERATOR"}

    for role in ("operator", "auditor"):
        token = getattr(rbac_env, f"{role}_token")
        resp = await client.post(url, json=add_body, headers=bearer(token))
        assert resp.status_code == 403
        problem(resp)

    added = await client.post(url, json=add_body, headers=bearer(rbac_env.owner_token))
    assert added.status_code == 201
    assert added.json()["data"]["role"] == "REDTEAM_OPERATOR"
    assert added.json()["data"]["user_id"] == new_user["id"]

    # Members with manage permission cannot be modified by non-owners either.
    patch_url = f"{url}/{new_user['id']}"
    for role in ("operator", "auditor"):
        token = getattr(rbac_env, f"{role}_token")
        resp = await client.patch(
            patch_url, json={"role": "SECURITY_AUDITOR"}, headers=bearer(token)
        )
        assert resp.status_code == 403
        resp_delete = await client.delete(patch_url, headers=bearer(token))
        assert resp_delete.status_code == 403
        assert new_token  # token remains valid for the new member


async def test_member_lifecycle_errors_and_last_owner_protection(
    client: AsyncClient, rbac_env: SimpleNamespace
) -> None:
    base = f"/api/v1/workspaces/{rbac_env.ws_id}/members"

    missing_user = await client.post(
        base,
        json={"email": "ghost@example.com", "role": "SECURITY_AUDITOR"},
        headers=bearer(rbac_env.owner_token),
    )
    assert missing_user.status_code == 404

    system_admin_role = await client.post(
        base,
        json={"email": "owner@example.com", "role": "SYSTEM_ADMIN"},
        headers=bearer(rbac_env.owner_token),
    )
    assert system_admin_role.status_code == 422
    assert problem(system_admin_role)["code"] == "validation_error"

    duplicate = await client.post(
        base,
        json={"email": "operator@example.com", "role": "REDTEAM_OPERATOR"},
        headers=bearer(rbac_env.owner_token),
    )
    assert duplicate.status_code == 409

    unknown_id = uuid.uuid4()
    assert (
        await client.patch(
            f"{base}/{unknown_id}",
            json={"role": "SECURITY_AUDITOR"},
            headers=bearer(rbac_env.owner_token),
        )
    ).status_code == 404
    assert (
        await client.delete(f"{base}/{unknown_id}", headers=bearer(rbac_env.owner_token))
    ).status_code == 404

    # The last owner cannot be demoted or removed.
    demote = await client.patch(
        f"{base}/{rbac_env.owner_user['id']}",
        json={"role": "REDTEAM_OPERATOR"},
        headers=bearer(rbac_env.owner_token),
    )
    assert demote.status_code == 409
    assert problem(demote)["code"] == "conflict"

    remove = await client.delete(
        f"{base}/{rbac_env.owner_user['id']}", headers=bearer(rbac_env.owner_token)
    )
    assert remove.status_code == 409

    # Promote the operator to owner, then demoting the original owner is allowed.
    promote = await client.patch(
        f"{base}/{rbac_env.operator_user['id']}",
        json={"role": "WORKSPACE_OWNER"},
        headers=bearer(rbac_env.owner_token),
    )
    assert promote.status_code == 200
    assert promote.json()["data"]["role"] == "WORKSPACE_OWNER"

    demote_now = await client.patch(
        f"{base}/{rbac_env.owner_user['id']}",
        json={"role": "REDTEAM_OPERATOR"},
        headers=bearer(rbac_env.operator_token),
    )
    assert demote_now.status_code == 200
    assert demote_now.json()["data"]["role"] == "REDTEAM_OPERATOR"

    # Future owner can remove the previous owner from the workspace.
    removed = await client.delete(
        f"{base}/{rbac_env.owner_user['id']}", headers=bearer(rbac_env.operator_token)
    )
    assert removed.status_code == 200
    assert removed.json()["data"] == {
        "user_id": rbac_env.owner_user["id"],
        "removed": True,
    }

    listing = await client.get(base, headers=bearer(rbac_env.operator_token))
    assert listing.status_code == 200
    member_ids = {item["user_id"] for item in listing.json()["data"]}
    assert rbac_env.owner_user["id"] not in member_ids
    assert rbac_env.operator_user["id"] in member_ids


async def test_member_changes_are_audited(
    client: AsyncClient, rbac_env: SimpleNamespace, db_session: AsyncSession
) -> None:
    base = f"/api/v1/workspaces/{rbac_env.ws_id}/members"
    _, dave = await register(client, "dave@example.com")

    added = await client.post(
        base,
        json={"email": "dave@example.com", "role": "SECURITY_AUDITOR"},
        headers=bearer(rbac_env.owner_token),
    )
    assert added.status_code == 201
    changed = await client.patch(
        f"{base}/{dave['id']}",
        json={"role": "REDTEAM_OPERATOR"},
        headers=bearer(rbac_env.owner_token),
    )
    assert changed.status_code == 200
    removed = await client.delete(f"{base}/{dave['id']}", headers=bearer(rbac_env.owner_token))
    assert removed.status_code == 200

    rows = (
        await db_session.execute(
            select(AuditLog)
            .where(
                AuditLog.workspace_id == rbac_env.ws_id,
                AuditLog.resource_id == dave["id"],
            )
            .order_by(AuditLog.id.asc())
        )
    ).scalars().all()
    by_action = {row.action: row for row in rows}

    assert by_action["workspace.member.added"].after_snapshot == {
        "email": "dave@example.com",
        "role": "SECURITY_AUDITOR",
    }
    role_change = by_action["workspace.member.role_changed"]
    assert role_change.before_snapshot["role"] == "SECURITY_AUDITOR"
    assert role_change.after_snapshot["role"] == "REDTEAM_OPERATOR"
    assert role_change.actor_user_id is not None
    assert by_action["workspace.member.removed"].before_snapshot["role"] == "REDTEAM_OPERATOR"

    # Snapshot rows are exposed read-only through the audit API.
    api_rows = await client.get(
        f"/api/v1/workspaces/{rbac_env.ws_id}/audit-logs?limit=100",
        headers=bearer(rbac_env.owner_token),
    )
    actions = {item["action"] for item in api_rows.json()["data"]}
    assert {
        "workspace.member.added",
        "workspace.member.role_changed",
        "workspace.member.removed",
    } <= actions


async def test_system_admin_can_operate_any_workspace(
    client: AsyncClient, rbac_env: SimpleNamespace
) -> None:
    ws_id = rbac_env.ws_id
    read_members = await client.get(
        f"/api/v1/workspaces/{ws_id}/members", headers=bearer(rbac_env.admin_token)
    )
    assert read_members.status_code == 200
    assert len(read_members.json()["data"]) == 3

    patch = await client.patch(
        f"/api/v1/workspaces/{ws_id}",
        json={"name": "Admin Renamed"},
        headers=bearer(rbac_env.admin_token),
    )
    assert patch.status_code == 200
    assert patch.json()["data"]["name"] == "Admin Renamed"

    await register(client, "extra@example.com")
    add = await add_member(
        client, rbac_env.admin_token, ws_id, "extra@example.com", "SECURITY_AUDITOR"
    )
    assert add.status_code == 201


async def test_cross_tenant_member_management_is_blocked(
    client: AsyncClient, rbac_env: SimpleNamespace
) -> None:
    bob_token, _ = await register(client, "bob@example.com")
    bob_ws = await create_workspace(client, bob_token, "Bob Workspace")
    target = f"/api/v1/workspaces/{rbac_env.ws_id}/members"

    assert (
        await client.get(target, headers=bearer(bob_token))
    ).status_code == 404
    assert (
        await client.post(
            target,
            json={"email": "owner@example.com", "role": "SECURITY_AUDITOR"},
            headers=bearer(bob_token),
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"{target}/{rbac_env.auditor_user['id']}",
            json={"role": "WORKSPACE_OWNER"},
            headers=bearer(bob_token),
        )
    ).status_code == 404
    assert (
        await client.delete(
            f"{target}/{rbac_env.auditor_user['id']}", headers=bearer(bob_token)
        )
    ).status_code == 404

    # Bob's own workspace is separate and untouched.
    bob_members = await client.get(
        f"/api/v1/workspaces/{bob_ws['id']}/members", headers=bearer(bob_token)
    )
    assert bob_members.status_code == 200
    assert len(bob_members.json()["data"]) == 1
