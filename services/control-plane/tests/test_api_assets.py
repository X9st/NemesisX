"""Integration tests: asset CRUD and the Asset DSL query API."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import Severity
from app.domain.models.engagement import Engagement
from app.domain.models.finding import Finding
from tests.helpers import (
    bearer,
    create_asset,
    create_user_and_join,
    create_workspace,
    problem,
    register,
)


# Assets and DSL query API
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture()
async def assets_env(
    client: AsyncClient, db_session: AsyncSession
) -> SimpleNamespace:
    _, _ = await register(client, "root@example.com")
    owner_a, user_a = await register(client, "a-owner@example.com")
    owner_b, user_b = await register(client, "b-owner@example.com")
    ws_a = await create_workspace(client, owner_a, "Assets A")
    ws_b = await create_workspace(client, owner_b, "Assets B")
    auditor_a, _ = await create_user_and_join(
        client, owner_a, ws_a["id"], "a-auditor@example.com", "SECURITY_AUDITOR"
    )

    definitions_a = [
        {
            "asset_type": "WEB_APP",
            "identifier": "https://api.example.com",
            "tags": ["prod", "external"],
            "tech_stack": ["nginx", "spring-boot"],
            "risk_score": 8.5,
            "port": 443,
        },
        {
            "asset_type": "WEB_APP",
            "identifier": "https://admin.example.com",
            "tags": ["internal"],
            "tech_stack": ["nginx"],
            "risk_score": 6.0,
            "source": "SAST_EXTRACTED",
        },
        {
            "asset_type": "API_ENDPOINT",
            "identifier": "https://hooks.partner.io/v1/notify",
            "tags": ["prod"],
            "tech_stack": ["fastapi"],
            "risk_score": 7.2,
            "port": 8443,
            "source": "EXTERNAL_SYNC",
        },
        {
            "asset_type": "DOMAIN",
            "identifier": "portal.example.com",
            "tags": ["prod", "external"],
            "tech_stack": ["vue"],
            "risk_score": 3.0,
            "source": "DISCOVERED",
        },
    ]
    created_a: dict[str, Any] = {}
    for spec in definitions_a:
        resp = await create_asset(client, owner_a, ws_a["id"], **spec)
        assert resp.status_code == 201, resp.text
        asset = resp.json()["data"]
        created_a[asset["normalized_host"]] = asset

    resp_b1 = await create_asset(
        client,
        owner_b,
        ws_b["id"],
        asset_type="WEB_APP",
        identifier="https://api.example.com",
        tags=["prod", "external"],
        tech_stack=["spring-boot"],
        risk_score=9.9,
    )
    assert resp_b1.status_code == 201
    asset_b1 = resp_b1.json()["data"]

    resp_b2 = await create_asset(
        client,
        owner_b,
        ws_b["id"],
        asset_type="WEB_APP",
        identifier="https://secret.other.com",
        tags=["prod"],
        tech_stack=["nginx"],
        risk_score=9.0,
    )
    assert resp_b2.status_code == 201

    # Attach one finding to api.example.com in each workspace.
    for ws_id, asset_id, tag in (
        (ws_a["id"], created_a["api.example.com"]["id"], "a"),
        (ws_b["id"], asset_b1["id"], "b"),
    ):
        engagement = Engagement(workspace_id=uuid.UUID(ws_id), name=f"Engagement {tag}")
        db_session.add(engagement)
        await db_session.flush()
        db_session.add(
            Finding(
                workspace_id=uuid.UUID(ws_id),
                engagement_id=engagement.id,
                asset_id=uuid.UUID(asset_id),
                fingerprint=tag * 64,
                title="IDOR on order detail",
                vuln_class="IDOR",
                severity=Severity.HIGH,
            )
        )
    await db_session.commit()

    return SimpleNamespace(
        ws_a=ws_a["id"],
        ws_b=ws_b["id"],
        owner_a=owner_a,
        owner_b=owner_b,
        auditor_a=auditor_a,
        assets_a=created_a,
        asset_b1=asset_b1,
        user_a=user_a,
        user_b=user_b,
    )


async def _query(
    client: AsyncClient,
    token: str,
    ws_id: str,
    query: str,
    *,
    limit: int | None = None,
    offset: int | None = None,
) -> Any:
    body: dict[str, Any] = {"query": query}
    if limit is not None:
        body["limit"] = limit
    if offset is not None:
        body["offset"] = offset
    return await client.post(
        f"/api/v1/workspaces/{ws_id}/assets/query", json=body, headers=bearer(token)
    )


async def test_asset_create_duplicate_and_normalization(
    client: AsyncClient, assets_env: SimpleNamespace
) -> None:
    api_asset = assets_env.assets_a["api.example.com"]
    assert api_asset["normalized_host"] == "api.example.com"
    assert api_asset["port"] == 443
    assert assets_env.assets_a["hooks.partner.io"]["normalized_host"] == "hooks.partner.io"
    assert assets_env.assets_a["admin.example.com"]["source"] == "SAST_EXTRACTED"

    duplicate = await create_asset(
        client,
        assets_env.owner_a,
        assets_env.ws_a,
        asset_type="WEB_APP",
        identifier="https://api.example.com",
    )
    assert duplicate.status_code == 409
    assert problem(duplicate)["code"] == "conflict"

    # The same identifier is allowed in another workspace (seeded in both).
    assert assets_env.asset_b1["identifier"] == "https://api.example.com"
    assert assets_env.asset_b1["workspace_id"] == assets_env.ws_b
    assert assets_env.asset_b1["id"] != api_asset["id"]

    other_ws = await create_asset(
        client,
        assets_env.owner_b,
        assets_env.ws_b,
        asset_type="DOMAIN",
        identifier="only-b.example.com",
    )
    assert other_ws.status_code == 201

    invalid_type = await client.post(
        f"/api/v1/workspaces/{assets_env.ws_a}/assets",
        json={"asset_type": "MAINFRAME", "identifier": "x"},
        headers=bearer(assets_env.owner_a),
    )
    assert invalid_type.status_code == 422

    invalid_risk = await client.post(
        f"/api/v1/workspaces/{assets_env.ws_a}/assets",
        json={"asset_type": "DOMAIN", "identifier": "x.example.com", "risk_score": 11},
        headers=bearer(assets_env.owner_a),
    )
    assert invalid_risk.status_code == 422

    # Cross-tenant asset lookup is hidden.
    cross = await client.get(
        f"/api/v1/workspaces/{assets_env.ws_a}/assets/{api_asset['id']}",
        headers=bearer(assets_env.owner_b),
    )
    assert cross.status_code == 404


async def test_asset_query_filters_aggregates_and_tenant_isolation(
    client: AsyncClient, assets_env: SimpleNamespace
) -> None:
    async def run(query: str, *, token: str | None = None, **kwargs: Any) -> dict[str, Any]:
        resp = await _query(
            client,
            token or assets_env.owner_a,
            assets_env.ws_a,
            query,
            **kwargs,
        )
        assert resp.status_code == 200, (query, resp.text)
        return dict(resp.json())

    # Unfiltered query returns only workspace A assets (never workspace B's).
    everything = await run("risk >= 0")
    identifiers = {item["identifier"] for item in everything["data"]["items"]}
    assert identifiers == {
        "https://api.example.com",
        "https://admin.example.com",
        "https://hooks.partner.io/v1/notify",
        "portal.example.com",
    }
    assert all(item["workspace_id"] == assets_env.ws_a for item in everything["data"]["items"])
    aggregates = everything["data"]["aggregates"]
    assert aggregates["total"] == 4
    assert aggregates["by_type"] == {"WEB_APP": 2, "API_ENDPOINT": 1, "DOMAIN": 1}
    assert aggregates["by_source"] == {
        "MANUAL": 1,
        "SAST_EXTRACTED": 1,
        "EXTERNAL_SYNC": 1,
        "DISCOVERED": 1,
    }
    assert aggregates["max_risk"] == 8.5
    assert abs(aggregates["avg_risk"] - 6.175) < 1e-3
    assert everything["meta"]["pagination"]["total"] == 4

    # The docs/02 example query.
    doc_query = (
        '(type = "WEB_APP" OR type = "API_ENDPOINT") AND tech ~ "spring" '
        'AND tag IN ("prod", "external") AND risk >= 7.0'
    )
    doc_result = await run(doc_query)
    assert [item["identifier"] for item in doc_result["data"]["items"]] == [
        "https://api.example.com"
    ]

    host_result = await run('host ~ "example.com"')
    assert {item["normalized_host"] for item in host_result["data"]["items"]} == {
        "api.example.com",
        "admin.example.com",
        "portal.example.com",
    }

    assert [
        item["normalized_host"]
        for item in (await run("port = 443"))["data"]["items"]
    ] == ["api.example.com"]
    assert [
        item["normalized_host"]
        for item in (await run("port >= 8443"))["data"]["items"]
    ] == ["hooks.partner.io"]

    sast_only = await run('source = "SAST_EXTRACTED"')
    assert [item["normalized_host"] for item in sast_only["data"]["items"]] == [
        "admin.example.com"
    ]

    prod_not_external = await run('tag = "prod" AND NOT tag = "external"')
    assert [item["normalized_host"] for item in prod_not_external["data"]["items"]] == [
        "hooks.partner.io"
    ]

    nginx = await run('tech = "nginx"')
    assert {item["normalized_host"] for item in nginx["data"]["items"]} == {
        "api.example.com",
        "admin.example.com",
    }
    non_nginx = await run('tech != "nginx"')
    assert {item["normalized_host"] for item in non_nginx["data"]["items"]} == {
        "hooks.partner.io",
        "portal.example.com",
    }

    with_finding = await run("has_finding = true")
    assert [item["identifier"] for item in with_finding["data"]["items"]] == [
        "https://api.example.com"
    ]
    without_finding = await run("has_finding = false")
    assert without_finding["meta"]["pagination"]["total"] == 3

    # Paging
    page_one = await run("risk >= 0", limit=2, offset=0)
    assert len(page_one["data"]["items"]) == 2
    assert page_one["meta"]["pagination"] == {
        "total": 4,
        "limit": 2,
        "offset": 0,
        "has_more": True,
    }
    page_last = await run("risk >= 0", limit=2, offset=3)
    assert len(page_last["data"]["items"]) == 1
    assert page_last["meta"]["pagination"]["has_more"] is False

    # Same DSL against workspace B returns only its own assets (including the
    # finding subquery, which must not correlate across tenants).
    ws_b_all = await _query(client, assets_env.owner_b, assets_env.ws_b, "risk >= 0")
    assert ws_b_all.status_code == 200
    assert ws_b_all.json()["meta"]["pagination"]["total"] == 2
    ws_b_finding = await _query(client, assets_env.owner_b, assets_env.ws_b, "has_finding = true")
    b_items = ws_b_finding.json()["data"]["items"]
    assert len(b_items) == 1
    assert b_items[0]["workspace_id"] == assets_env.ws_b
    assert b_items[0]["identifier"] == "https://api.example.com"


async def test_asset_query_injection_is_parameterized(
    client: AsyncClient, assets_env: SimpleNamespace
) -> None:
    injection = await _query(
        client,
        assets_env.owner_a,
        assets_env.ws_a,
        "host = \"x' OR '1'='1\"",
    )
    assert injection.status_code == 200
    assert injection.json()["data"]["items"] == []
    assert injection.json()["data"]["aggregates"]["total"] == 0

    mixed = await _query(
        client,
        assets_env.owner_a,
        assets_env.ws_a,
        'host = "api.example.com" OR 1=1',
    )
    assert mixed.status_code == 422
    assert problem(mixed)["code"] == "dsl_syntax_error"


async def test_asset_query_error_responses_and_permissions(
    client: AsyncClient, assets_env: SimpleNamespace
) -> None:
    syntax = await _query(client, assets_env.owner_a, assets_env.ws_a, 'type = "WEB_APP" AND')
    assert syntax.status_code == 422
    syntax_body = problem(syntax)
    assert syntax_body["code"] == "dsl_syntax_error"
    assert isinstance(syntax_body["position"], int)

    deep = await _query(
        client, assets_env.owner_a, assets_env.ws_a, "(" * 7 + 'risk >= 1' + ")" * 7
    )
    assert deep.status_code == 422
    assert problem(deep)["code"] == "dsl_limit_exceeded"

    invalid = await _query(client, assets_env.owner_a, assets_env.ws_a, 'type = "NOPE"')
    assert invalid.status_code == 422
    assert problem(invalid)["code"] == "dsl_validation_error"

    unauth = await client.post(
        f"/api/v1/workspaces/{assets_env.ws_a}/assets/query", json={"query": "risk >= 0"}
    )
    assert unauth.status_code == 401

    outsider = await _query(client, assets_env.owner_b, assets_env.ws_a, "risk >= 0")
    assert outsider.status_code == 404

    auditor = await _query(client, assets_env.auditor_a, assets_env.ws_a, "risk >= 0")
    assert auditor.status_code == 200

    # Querying an asset from another workspace by id is hidden.
    cross = await client.get(
        f"/api/v1/workspaces/{assets_env.ws_b}/assets/{assets_env.asset_b1['id']}",
        headers=bearer(assets_env.owner_b),
    )
    assert cross.status_code == 200
    cross_wrong_ws = await client.get(
        f"/api/v1/workspaces/{assets_env.ws_a}/assets/{assets_env.asset_b1['id']}",
        headers=bearer(assets_env.owner_a),
    )
    assert cross_wrong_ws.status_code == 404
