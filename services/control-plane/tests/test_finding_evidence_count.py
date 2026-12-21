"""Finding list/detail exposes live evidence capsule counts."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient

from app.domain.enums import FindingStatus, Severity
from app.domain.models.finding import EvidenceCapsule, Finding
from tests.helpers import bearer, create_asset, create_workspace, register


async def test_finding_evidence_count_in_list_and_detail(
    client: AsyncClient, db_session: Any
) -> None:
    token, _ = await register(client, "ev-owner@example.com")
    workspace = await create_workspace(client, token, "Evidence WS")
    ws_id = str(workspace["id"])
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={"name": "证据计数任务", "operation_mode": "READ_ONLY"},
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    engagement_id = uuid.UUID(created.json()["data"]["id"])
    asset_resp = await create_asset(
        client, token, ws_id, asset_type="WEB_APP", identifier="https://ev.example"
    )
    asset_id = uuid.UUID(asset_resp.json()["data"]["id"])

    with_evidence = Finding(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=engagement_id,
        asset_id=asset_id,
        fingerprint="e" * 64,
        title="有证据漏洞",
        vuln_class="SQLI",
        severity=Severity.HIGH,
        status=FindingStatus.CONFIRMED,
    )
    without_evidence = Finding(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=engagement_id,
        asset_id=asset_id,
        fingerprint="f" * 64,
        title="无证据漏洞",
        vuln_class="XSS",
        severity=Severity.LOW,
        status=FindingStatus.TRIAGING,
    )
    db_session.add_all([with_evidence, without_evidence])
    await db_session.flush()
    for index in range(2):
        db_session.add(
            EvidenceCapsule(
                finding_id=with_evidence.id,
                capsule_type="HTTP_TRAFFIC",
                s3_object_key=f"runner://ev-{index}",
                sha256_checksum=f"{index + 1}" * 64,
                summary_meta={},
            )
        )
    await db_session.commit()

    listed = await client.get(
        f"/api/v1/workspaces/{ws_id}/findings", headers=bearer(token)
    )
    assert listed.status_code == 200, listed.text
    by_title = {item["title"]: item for item in listed.json()["data"]}
    assert by_title["有证据漏洞"]["evidence_count"] == 2
    assert by_title["无证据漏洞"]["evidence_count"] == 0
