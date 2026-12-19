"""Engagement list aggregation: finding_counts grouped per engagement."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from httpx import AsyncClient

from app.domain.enums import FindingStatus, Severity
from app.domain.models.finding import Finding
from tests.helpers import bearer, create_asset, create_workspace, register


async def test_engagement_list_finding_counts_grouped(
    client: AsyncClient, db_session: Any
) -> None:
    await register(client, "root@example.com")
    token, _ = await register(client, "counts-owner@example.com")
    workspace = await create_workspace(client, token, "Counts WS")
    ws_id = workspace["id"]

    engagement_ids: list[str] = []
    for name in ("任务 A", "任务 B", "任务 C"):
        resp = await client.post(
            f"/api/v1/workspaces/{ws_id}/engagements",
            json={"name": name},
            headers=bearer(token),
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["finding_counts"] == {
            "critical": 0,
            "high": 0,
            "medium": 0,
            "low": 0,
        }
        engagement_ids.append(data["id"])

    asset_resp = await create_asset(
        client,
        token,
        ws_id,
        asset_type="WEB_APP",
        identifier="https://counts.example",
    )
    assert asset_resp.status_code == 201, asset_resp.text
    asset_id = uuid.UUID(asset_resp.json()["data"]["id"])

    def make_finding(
        engagement_id: str,
        severity: Severity,
        fingerprint: str,
        *,
        deleted_at: datetime | None = None,
        status: FindingStatus = FindingStatus.TRIAGING,
    ) -> Finding:
        return Finding(
            workspace_id=uuid.UUID(ws_id),
            engagement_id=uuid.UUID(engagement_id),
            asset_id=asset_id,
            fingerprint=fingerprint,
            title=f"finding-{fingerprint[:6]}",
            vuln_class="SQLI",
            severity=severity,
            status=status,
            deleted_at=deleted_at,
        )

    rows = [
        make_finding(engagement_ids[0], Severity.CRITICAL, "a" * 64),
        make_finding(engagement_ids[0], Severity.CRITICAL, "b" * 64),
        make_finding(
            engagement_ids[0],
            Severity.HIGH,
            "c" * 64,
            status=FindingStatus.CONFIRMED,
        ),
        make_finding(engagement_ids[0], Severity.MEDIUM, "d" * 64),
        make_finding(engagement_ids[0], Severity.LOW, "e" * 64),
        # Soft-deleted and INFO findings are excluded from the four buckets.
        make_finding(
            engagement_ids[0],
            Severity.LOW,
            "f" * 64,
            deleted_at=datetime.now(UTC),
        ),
        make_finding(engagement_ids[0], Severity.INFO, "1" * 64),
        make_finding(engagement_ids[1], Severity.HIGH, "2" * 64),
        make_finding(engagement_ids[1], Severity.MEDIUM, "3" * 64),
    ]
    db_session.add_all(rows)
    await db_session.commit()

    listed = await client.get(
        f"/api/v1/workspaces/{ws_id}/engagements", headers=bearer(token)
    )
    assert listed.status_code == 200, listed.text
    by_id = {item["id"]: item for item in listed.json()["data"]}
    assert by_id[engagement_ids[0]]["finding_counts"] == {
        "critical": 2,
        "high": 1,
        "medium": 1,
        "low": 1,
    }
    assert by_id[engagement_ids[1]]["finding_counts"] == {
        "critical": 0,
        "high": 1,
        "medium": 1,
        "low": 0,
    }
    assert by_id[engagement_ids[2]]["finding_counts"] == {
        "critical": 0,
        "high": 0,
        "medium": 0,
        "low": 0,
    }

    detail = await client.get(
        f"/api/v1/engagements/{engagement_ids[0]}", headers=bearer(token)
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["finding_counts"] == {
        "critical": 2,
        "high": 1,
        "medium": 1,
        "low": 1,
    }
