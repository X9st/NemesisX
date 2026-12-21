"""Asset hierarchy dimension counts and dimension-filtered queries."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from tests.helpers import bearer, create_asset, create_workspace, register


async def _setup(client: AsyncClient) -> tuple[str, dict[str, Any]]:
    token, _ = await register(client, "dim-owner@example.com")
    workspace = await create_workspace(client, token, "Dimension WS")
    return token, workspace


async def test_asset_dimensions_counts_and_filter(
    client: AsyncClient,
) -> None:
    token, workspace = await _setup(client)
    ws_id = str(workspace["id"])
    fixtures: list[dict[str, Any]] = [
        {"asset_type": "DOMAIN", "identifier": "example.com"},
        {"asset_type": "DOMAIN", "identifier": "api.example.com"},
        {
            "asset_type": "DOMAIN",
            "identifier": "https://svc.example.com:8443",
            "port": 8443,
        },
        {"asset_type": "IP", "identifier": "10.0.0.5", "normalized_host": "10.0.0.5"},
        {"asset_type": "WEB_APP", "identifier": "https://app.example.com"},
        {"asset_type": "API_ENDPOINT", "identifier": "https://api.example.com/v1/orders"},
    ]
    for item in fixtures:
        resp = await create_asset(client, token, ws_id, **item)
        assert resp.status_code == 201, resp.text

    dims = await client.get(
        f"/api/v1/workspaces/{ws_id}/assets/dimensions", headers=bearer(token)
    )
    assert dims.status_code == 200, dims.text
    data = dims.json()["data"]
    assert data["total"] == 6
    assert data["dimensions"] == {
        "root_domain": 1,
        "subdomain": 1,
        "ip": 1,
        "app": 1,
        "service": 1,
        "api": 1,
    }

    app = await client.post(
        f"/api/v1/workspaces/{ws_id}/assets/query",
        json={"query": "risk >= 0", "limit": 20, "offset": 0, "dimension": "app"},
        headers=bearer(token),
    )
    assert app.status_code == 200, app.text
    app_data = app.json()["data"]
    assert app_data["aggregates"]["total"] == 1
    assert [item["identifier"] for item in app_data["items"]] == [
        "https://app.example.com"
    ]

    service = await client.post(
        f"/api/v1/workspaces/{ws_id}/assets/query",
        json={"query": "risk >= 0", "limit": 20, "offset": 0, "dimension": "service"},
        headers=bearer(token),
    )
    assert service.status_code == 200, service.text
    assert [item["port"] for item in service.json()["data"]["items"]] == [8443]

    invalid = await client.post(
        f"/api/v1/workspaces/{ws_id}/assets/query",
        json={"query": "risk >= 0", "dimension": "unknown"},
        headers=bearer(token),
    )
    assert invalid.status_code == 422

    outsider, _ = await register(client, "dim-outsider@example.com")
    denied = await client.get(
        f"/api/v1/workspaces/{ws_id}/assets/dimensions", headers=bearer(outsider)
    )
    assert denied.status_code == 404
