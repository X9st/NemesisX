"""Shared helpers for API integration tests."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient, Response

DEFAULT_PASSWORD = "Str0ngPass!2026"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def register(
    client: AsyncClient,
    email: str,
    *,
    password: str = DEFAULT_PASSWORD,
    display_name: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Register a user and return (access_token, user_dict)."""
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": display_name or email.split("@")[0],
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    return str(data["access_token"]), dict(data["user"])


async def create_workspace(
    client: AsyncClient, token: str, name: str, slug: str | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {"name": name}
    if slug is not None:
        payload["slug"] = slug
    response = await client.post(
        "/api/v1/workspaces", json=payload, headers=bearer(token)
    )
    assert response.status_code == 201, response.text
    return dict(response.json()["data"])


async def add_member(
    client: AsyncClient, token: str, workspace_id: str, email: str, role: str
) -> Response:
    return await client.post(
        f"/api/v1/workspaces/{workspace_id}/members",
        json={"email": email, "role": role},
        headers=bearer(token),
    )


async def create_user_and_join(
    client: AsyncClient,
    owner_token: str,
    workspace_id: str,
    email: str,
    role: str,
) -> tuple[str, dict[str, Any]]:
    """Register a user, add them to the workspace with role, return token+user."""
    token, user = await register(client, email)
    response = await add_member(client, owner_token, workspace_id, email, role)
    assert response.status_code == 201, response.text
    return token, user


async def create_asset(
    client: AsyncClient,
    token: str,
    workspace_id: str,
    *,
    asset_type: str,
    identifier: str,
    tags: list[str] | None = None,
    tech_stack: list[str] | None = None,
    risk_score: float = 0.0,
    source: str = "MANUAL",
    port: int | None = None,
    normalized_host: str | None = None,
) -> Response:
    payload: dict[str, Any] = {
        "asset_type": asset_type,
        "identifier": identifier,
        "tech_stack": tech_stack or [],
        "tags": tags or [],
        "risk_score": risk_score,
        "source": source,
    }
    if port is not None:
        payload["port"] = port
    if normalized_host is not None:
        payload["normalized_host"] = normalized_host
    return await client.post(
        f"/api/v1/workspaces/{workspace_id}/assets",
        json=payload,
        headers=bearer(token),
    )


def problem(resp: Response) -> dict[str, Any]:
    """Assert an RFC 9457 problem+json response and return its body."""
    assert resp.headers["content-type"].startswith("application/problem+json"), resp.text
    body: dict[str, Any] = resp.json()
    assert body["status"] == resp.status_code
    assert body["title"]
    assert body["type"].startswith("https://nemesisx.dev/problems/")
    assert body["request_id"]
    return body
