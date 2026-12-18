"""Tests for PlaybookCompiler: YAML generation, persistence and 0-token self-check."""

from __future__ import annotations

import uuid

import yaml
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    EngagementStatus,
    EvidenceCapsuleType,
    FindingStatus,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    Severity,
)
from app.domain.models.engagement import Engagement
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.playbook.compiler import compile_and_verify_playbook
from tests.engine_fakes import FakeGateway
from tests.helpers import create_workspace, register


async def _seed_finding(
    client: AsyncClient, db_session: AsyncSession, *, with_capsule: bool = True
) -> tuple[Finding, uuid.UUID]:
    token, _ = await register(client, "pb-owner@example.com")
    workspace_id = uuid.UUID((await create_workspace(client, token, "Playbook WS"))["id"])
    engagement = Engagement(
        workspace_id=workspace_id,
        name="PB Engagement",
        status=EngagementStatus.RUNNING,
    )
    db_session.add(engagement)
    await db_session.flush()
    from app.domain.enums import AssetSource, AssetType
    from app.domain.models.asset import Asset

    asset = Asset(
        workspace_id=workspace_id,
        asset_type=AssetType.WEB_APP,
        identifier="http://127.0.0.1:8000",
        normalized_host="127.0.0.1",
        source=AssetSource.DISCOVERED,
        tech_stack=["fastapi"],
        tags=[],
        custom_attrs={},
        risk_score=5.0,
    )
    db_session.add(asset)
    await db_session.flush()
    finding = Finding(
        workspace_id=workspace_id,
        engagement_id=engagement.id,
        asset_id=asset.id,
        fingerprint="b" * 64,
        title="Order detail IDOR leaks owner phone",
        vuln_class="IDOR",
        severity=Severity.HIGH,
        cvss_score=8.1,
        status=FindingStatus.CONFIRMED,
        description_md="GET /api/v1/orders/10086 returned owner phone for another user",
        remediation_md="Enforce object ownership checks",
    )
    db_session.add(finding)
    await db_session.flush()
    if with_capsule:
        capsule = EvidenceCapsule(
            finding_id=finding.id,
            capsule_type=EvidenceCapsuleType.HTTP_TRAFFIC,
            s3_object_key="runner://evidence-sha",
            sha256_checksum="c" * 64,
            summary_meta={
                "request": {
                    "method": "GET",
                    "url": "http://127.0.0.1:8000/api/v1/orders/10086?verbose=1",
                    "headers": {
                        "Accept": "application/json",
                        "Authorization": "Bearer leaked-token",
                    },
                    "body": "",
                },
                "assertions": {
                    "status_code": 200,
                    "jsonpath_exists": "$.data.owner_phone",
                    "body_not_contains": "Access Denied",
                },
            },
        )
        db_session.add(capsule)
        await db_session.flush()
    await db_session.commit()
    return finding, engagement.id


async def test_compile_playbook_yaml_and_verified_self_check(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    finding, _ = await _seed_finding(client, db_session)
    gateway = FakeGateway()
    gateway.playbook_verdict = "STILL_VULNERABLE"

    outcome = await compile_and_verify_playbook(
        db_session, finding=finding, gateway=gateway, timeout_seconds=30.0
    )
    await db_session.commit()

    assert outcome.verdict == "STILL_VULNERABLE"
    assert outcome.is_verified is True
    document = yaml.safe_load(outcome.script_content)
    assert document["version"] == "1.0"
    assert document["id"].startswith("pb-idor-")
    assert document["severity"] == "HIGH"
    assert document["variables"] == {"base_url": "{{target.base_url}}"}
    assert len(document["steps"]) == 1
    step = document["steps"][0]
    assert step["id"] == "verify_core"
    assert step["request"]["method"] == "GET"
    assert step["request"]["url"] == "{{base_url}}/api/v1/orders/10086?verbose=1"
    assert step["request"]["headers"]["Accept"] == "application/json"
    # Sensitive headers become vault references instead of literal secrets.
    assert step["request"]["headers"]["Authorization"] == "{{vault.authorization}}"
    assert "leaked-token" not in outcome.script_content
    assert {"status_code": 200} in step["assert"]
    assert {"jsonpath_exists": "$.data.owner_phone"} in step["assert"]
    assert {"body_not_contains": "Access Denied"} in step["assert"]

    assert len(gateway.playbook_calls) == 1
    call = gateway.playbook_calls[0]
    assert call["variables"]["target.base_url"] == "http://127.0.0.1:8000"
    assert str(finding.engagement_id) == call["engagement_id"]

    playbook = await db_session.get(Playbook, outcome.playbook_id)
    assert playbook is not None
    assert playbook.format is PlaybookFormat.NEMESIS_YAML
    assert playbook.is_verified is True
    assert playbook.last_run_status is RetestResult.STILL_VULNERABLE
    assert playbook.version == 1
    retests = (await db_session.execute(select(RetestRun))).scalars().all()
    assert len(retests) == 1
    assert retests[0].execution_mode is RetestExecutionMode.DETERMINISTIC_PLAYBOOK
    assert retests[0].result is RetestResult.STILL_VULNERABLE
    assert retests[0].token_cost == 0


async def test_fixed_and_unavailable_self_check_marks_unverified(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    finding, _ = await _seed_finding(client, db_session)
    gateway = FakeGateway()
    gateway.playbook_verdict = "FIXED"
    first = await compile_and_verify_playbook(db_session, finding=finding, gateway=gateway)
    assert first.is_verified is False
    assert first.verdict == "FIXED"

    async def failing(**_kwargs: object) -> object:
        raise RuntimeError("runner offline")

    gateway.playbook_responder = failing
    second = await compile_and_verify_playbook(db_session, finding=finding, gateway=gateway)
    await db_session.commit()
    assert second.verdict == "INCONCLUSIVE"
    assert second.is_verified is False
    assert second.playbook_id == first.playbook_id

    playbooks = (await db_session.execute(select(Playbook))).scalars().all()
    assert len(playbooks) == 1  # upsert by unique finding_id
    assert playbooks[0].version == 2
    assert playbooks[0].is_verified is False
    assert playbooks[0].last_run_status is RetestResult.INCONCLUSIVE
    retests = (await db_session.execute(select(RetestRun))).scalars().all()
    assert len(retests) == 2
    assert all(run.token_cost == 0 for run in retests)


async def test_compile_without_evidence_capsule_uses_fallback_step(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    finding, _ = await _seed_finding(client, db_session, with_capsule=False)
    gateway = FakeGateway()
    outcome = await compile_and_verify_playbook(db_session, finding=finding, gateway=gateway)
    document = yaml.safe_load(outcome.script_content)
    step = document["steps"][0]
    assert step["request"]["url"] == "{{base_url}}/"
    assert step["assert"] == [{"status_code": 200}]
    assert gateway.playbook_calls[0]["variables"]["target.base_url"] == "http://target.invalid"
    assert finding.status is FindingStatus.CONFIRMED
