"""Milestone 4 replay and retest endpoint tests."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.domain.enums import (
    AssetSource,
    AssetType,
    EvidenceCapsuleType,
    FindingStatus,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    Severity,
)
from app.domain.models.asset import Asset
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import Engagement
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.engine.runner_bridge import (
    PlaybookOutcome,
    ReplayOutcome,
    RunnerCommandTimeout,
    RunnerUnavailableError,
)
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_user_and_join, create_workspace, register


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=7)
    gateway = FakeGateway()
    engine = make_test_engine(router, gateway)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(
            client=client, router=router, gateway=gateway, engine=engine
        )


async def _setup(client: AsyncClient) -> tuple[str, str, str]:
    token, _ = await register(client, "retest-owner@example.com")
    workspace = await create_workspace(client, token, "Retest WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "Retest Engagement", "operation_mode": "ACTIVE_VERIFY"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], response.json()["data"]["id"]


async def _seed_finding(
    db_session: Any,
    ws_id: str,
    eid: str,
    *,
    status: FindingStatus = FindingStatus.CONFIRMED,
    with_capsule: bool = True,
    with_playbook: bool = False,
) -> uuid.UUID:
    workspace_uuid = uuid.UUID(ws_id)
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    asset = Asset(
        workspace_id=workspace_uuid,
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
        workspace_id=workspace_uuid,
        engagement_id=engagement.id,
        asset_id=asset.id,
        fingerprint="f" * 64,
        title="Order detail IDOR leaks owner phone",
        vuln_class="IDOR",
        severity=Severity.HIGH,
        cvss_score=8.1,
        status=status,
        description_md="GET /api/v1/orders/10086 returned owner phone for another user",
        remediation_md="Enforce object ownership checks",
    )
    db_session.add(finding)
    await db_session.flush()
    if with_capsule:
        db_session.add(
            EvidenceCapsule(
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
        )
    if with_playbook:
        db_session.add(
            Playbook(
                workspace_id=workspace_uuid,
                finding_id=finding.id,
                format=PlaybookFormat.NEMESIS_YAML,
                script_content=(
                    "version: '1.0'\nid: pb-idor\nname: IDOR check\n"
                    "steps:\n  - id: step1\n    request:\n      method: GET\n"
                    "      url: '{{base_url}}/api/v1/orders/10086'\n"
                ),
                version=1,
                is_verified=True,
                last_run_status=RetestResult.STILL_VULNERABLE,
            )
        )
    await db_session.commit()
    return finding.id


async def _finding_status(db_session: Any, finding_id: uuid.UUID) -> FindingStatus:
    db_session.expire_all()
    row = await db_session.get(Finding, finding_id)
    assert row is not None
    return row.status


# ---------------------------------------------------------------------------
# Replay endpoint
# ---------------------------------------------------------------------------
async def test_replay_endpoint_forwards_to_gateway_and_audits(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, _ws, eid = await _setup(client)
    response = await client.post(
        f"/api/v1/engagements/{eid}/replay",
        json={
            "method": "post",
            "url": "http://127.0.0.1:8000/api/v1/orders/10086",
            "headers": {"Authorization": "Bearer top-secret", "X-Trace": "1"},
            "body": '{"owner":"other"}',
            "timeout_seconds": 5,
        },
        headers=bearer(token),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status_code"] == 200
    assert data["method"] == "POST"
    assert data["url"] == "http://127.0.0.1:8000/api/v1/orders/10086"
    assert "owner_phone" in data["body"]
    assert data["blocked"] is False
    assert data["evidence_sha256"] == "e" * 64
    call = api.gateway.replay_calls[0]
    assert call["engagement_id"] == eid
    assert call["method"] == "post"
    assert call["headers"] == {"Authorization": "Bearer top-secret", "X-Trace": "1"}
    assert call["body"] == '{"owner":"other"}'
    assert call["timeout_seconds"] == 5

    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "engagement.replay.http")
    )
    assert audit is not None
    assert audit.after_snapshot is not None
    assert audit.after_snapshot["status_code"] == 200
    assert audit.after_snapshot["header_names"] == ["Authorization", "X-Trace"]
    assert "top-secret" not in json.dumps(audit.after_snapshot)


async def test_replay_endpoint_rbac(api: SimpleNamespace) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    payload = {"method": "GET", "url": "http://127.0.0.1:8000/health"}
    url = f"/api/v1/engagements/{eid}/replay"

    anonymous = await client.post(url, json=payload)
    assert anonymous.status_code == 401

    outsider_token, _ = await register(client, "replay-outsider@example.com")
    outsider = await client.post(url, json=payload, headers=bearer(outsider_token))
    assert outsider.status_code == 404

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "replay-auditor@example.com", "SECURITY_AUDITOR"
    )
    auditor = await client.post(url, json=payload, headers=bearer(auditor_token))
    assert auditor.status_code == 403
    assert api.gateway.replay_calls == []


async def test_replay_endpoint_maps_runner_errors(api: SimpleNamespace) -> None:
    client: AsyncClient = api.client
    token, _ws, eid = await _setup(client)
    url = f"/api/v1/engagements/{eid}/replay"
    payload = {"method": "GET", "url": "http://127.0.0.1:8000/health"}

    async def unavailable(**_kwargs: Any) -> Any:
        raise RunnerUnavailableError("no online runner nodes are connected")

    api.gateway.replay_responder = unavailable
    res = await client.post(url, json=payload, headers=bearer(token))
    assert res.status_code == 503
    assert res.headers["content-type"].startswith("application/problem+json")
    assert res.json()["code"] == "service_unavailable"
    assert res.json()["title"] == "Service Unavailable"

    async def timed_out(**_kwargs: Any) -> Any:
        raise RunnerCommandTimeout("replay http timed out after 5s")

    api.gateway.replay_responder = timed_out
    res = await client.post(url, json=payload, headers=bearer(token))
    assert res.status_code == 504
    assert res.json()["code"] == "gateway_timeout"
    assert "timed out" in res.json()["detail"]

    async def bad_url(**_kwargs: Any) -> Any:
        raise ValueError("invalid target url")

    api.gateway.replay_responder = bad_url
    res = await client.post(url, json=payload, headers=bearer(token))
    assert res.status_code == 400
    assert res.json()["code"] == "bad_request"

    invalid = await client.post(url, json={"method": "GET"}, headers=bearer(token))
    assert invalid.status_code == 422


# ---------------------------------------------------------------------------
# Retests endpoints
# ---------------------------------------------------------------------------
async def test_deterministic_retest_still_vulnerable_and_fixed(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(db_session, ws_id, eid, with_playbook=True)
    url = f"/api/v1/findings/{finding_id}/retests"

    api.gateway.playbook_verdict = "STILL_VULNERABLE"
    first = await client.post(
        url, json={"mode": "deterministic"}, headers=bearer(token)
    )
    assert first.status_code == 201, first.text
    data = first.json()["data"]
    assert data["execution_mode"] == RetestExecutionMode.DETERMINISTIC_PLAYBOOK.value
    assert data["result"] == RetestResult.STILL_VULNERABLE.value
    assert data["token_cost"] == 0
    assert data["playbook_id"] is not None
    assert data["reason"] == "fake self-check"
    assert data["replay"] is None
    call = api.gateway.playbook_calls[0]
    assert call["engagement_id"] == eid
    assert call["variables"] == {"target.base_url": "http://127.0.0.1:8000"}
    assert "GET" in call["playbook_yaml"]
    assert await _finding_status(db_session, finding_id) is FindingStatus.CONFIRMED

    api.gateway.playbook_verdict = "FIXED"
    second = await client.post(
        url, json={"mode": "deterministic"}, headers=bearer(token)
    )
    assert second.status_code == 201, second.text
    assert second.json()["data"]["result"] == RetestResult.FIXED.value
    assert second.json()["data"]["token_cost"] == 0
    assert await _finding_status(db_session, finding_id) is FindingStatus.FIXED

    history = await client.get(url, headers=bearer(token))
    assert history.status_code == 200
    items = history.json()["data"]
    assert [item["result"] for item in items] == ["FIXED", "STILL_VULNERABLE"]
    playbook = await db_session.scalar(select(Playbook))
    assert playbook is not None
    assert playbook.last_run_status is RetestResult.FIXED


async def test_deterministic_still_vulnerable_reopens_fixed_finding(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(
        db_session, ws_id, eid, status=FindingStatus.FIXED, with_playbook=True
    )
    api.gateway.playbook_verdict = "STILL_VULNERABLE"
    response = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "deterministic"},
        headers=bearer(token),
    )
    assert response.status_code == 201
    assert await _finding_status(db_session, finding_id) is FindingStatus.REOPENED


async def test_ai_fallback_without_playbook_replays_and_verifies(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(
        db_session, ws_id, eid, status=FindingStatus.TRIAGING, with_playbook=False
    )
    api.router.push(
        "VERIFIER",
        {
            "confirmed": True,
            "title": "IDOR still reproducible",
            "vuln_class": "IDOR",
            "severity": "HIGH",
            "cvss_score": 8.1,
            "description_md": "owner_phone still leaked",
            "remediation_md": "enforce ownership",
            "confidence": 0.85,
        },
    )
    response = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "auto"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["execution_mode"] == RetestExecutionMode.AI_ADAPTIVE_FALLBACK.value
    assert data["result"] == RetestResult.STILL_VULNERABLE.value
    assert data["token_cost"] == 14
    assert data["replay"]["status_code"] == 200
    assert "owner_phone" in data["replay"]["body"]
    assert "IDOR still reproducible" in data["reason"]
    assert data["playbook_id"] is None

    call = api.gateway.replay_calls[0]
    assert call["engagement_id"] == eid
    assert call["method"] == "GET"
    assert call["url"] == "http://127.0.0.1:8000/api/v1/orders/10086?verbose=1"
    assert call["headers"]["Authorization"] == "Bearer leaked-token"
    assert call["body"] is None

    verifier_requests = api.router.requests_for("VERIFIER")
    assert len(verifier_requests) == 1
    prompt = verifier_requests[0].messages[0].content
    assert "Order detail IDOR leaks owner phone" in prompt
    assert "deterministic_verdict=INCONCLUSIVE" in prompt
    assert await _finding_status(db_session, finding_id) is FindingStatus.CONFIRMED

    runs = (
        (await db_session.execute(select(RetestRun).order_by(RetestRun.created_at.asc())))
        .scalars()
        .all()
    )
    assert len(runs) == 2
    assert runs[0].execution_mode is RetestExecutionMode.DETERMINISTIC_PLAYBOOK
    assert runs[0].result is RetestResult.INCONCLUSIVE
    assert runs[0].token_cost == 0
    assert runs[1].execution_mode is RetestExecutionMode.AI_ADAPTIVE_FALLBACK
    assert runs[1].token_cost == 14
    assert runs[1].result is RetestResult.STILL_VULNERABLE
    assert runs[1].evidence_capsule_id is not None


async def test_auto_falls_back_to_ai_after_inconclusive_playbook(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(
        db_session, ws_id, eid, status=FindingStatus.CONFIRMED, with_playbook=True
    )

    async def inconclusive(**_kwargs: Any) -> PlaybookOutcome:
        return PlaybookOutcome(
            verdict="INCONCLUSIVE", reason="signature no longer matches", task_id="task-pb"
        )

    api.gateway.playbook_responder = inconclusive
    api.router.push(
        "VERIFIER",
        {
            "confirmed": False,
            "title": "Access denied after fix",
            "vuln_class": "IDOR",
            "severity": "HIGH",
            "description_md": "Endpoint now returns 403 for cross-tenant access",
            "remediation_md": "none",
            "confidence": 0.92,
        },
    )
    response = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "auto"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["execution_mode"] == RetestExecutionMode.AI_ADAPTIVE_FALLBACK.value
    assert data["result"] == RetestResult.FIXED.value
    assert data["token_cost"] == 14
    assert data["replay"]["status_code"] == 200
    assert "not confirmed" in data["reason"]
    assert len(api.gateway.playbook_calls) == 1
    assert len(api.gateway.replay_calls) == 1
    assert await _finding_status(db_session, finding_id) is FindingStatus.FIXED

    history = await client.get(
        f"/api/v1/findings/{finding_id}/retests", headers=bearer(token)
    )
    items = history.json()["data"]
    assert [item["execution_mode"] for item in items] == [
        RetestExecutionMode.AI_ADAPTIVE_FALLBACK.value,
        RetestExecutionMode.DETERMINISTIC_PLAYBOOK.value,
    ]
    assert [item["result"] for item in items] == ["FIXED", "INCONCLUSIVE"]
    assert items[1]["token_cost"] == 0

    count = await db_session.scalar(select(func.count()).select_from(RetestRun))
    assert count == 2
    playbook = await db_session.scalar(select(Playbook))
    assert playbook is not None
    assert playbook.last_run_status is RetestResult.INCONCLUSIVE


async def test_ai_mode_skips_playbook_and_handles_low_confidence(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(
        db_session, ws_id, eid, status=FindingStatus.CONFIRMED, with_playbook=True
    )
    api.router.push(
        "VERIFIER",
        {"confirmed": False, "confidence": 0.25, "description_md": "unclear response"},
    )
    response = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "ai"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["execution_mode"] == RetestExecutionMode.AI_ADAPTIVE_FALLBACK.value
    assert data["result"] == RetestResult.INCONCLUSIVE.value
    assert api.gateway.playbook_calls == []
    assert len(api.gateway.replay_calls) == 1
    assert await _finding_status(db_session, finding_id) is FindingStatus.CONFIRMED


async def test_ai_blocked_replay_is_inconclusive_without_llm_call(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(db_session, ws_id, eid, with_playbook=False)
    api.gateway.replay_responder = lambda **_kwargs: ReplayOutcome(
        status_code=403,
        blocked=True,
        block_reason="OUT_OF_SCOPE",
        url="http://127.0.0.1:8000/api/v1/orders/10086",
        method="GET",
    )
    response = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "ai"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["result"] == RetestResult.INCONCLUSIVE.value
    assert data["token_cost"] == 0
    assert data["replay"]["blocked"] is True
    assert data["replay"]["block_reason"] == "OUT_OF_SCOPE"
    assert "blocked" in data["reason"]
    assert api.router.requests_for("VERIFIER") == []


async def test_deterministic_error_and_auto_fallback_after_error(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(db_session, ws_id, eid, with_playbook=True)

    async def offline(**_kwargs: Any) -> Any:
        raise RunnerUnavailableError("no online runner nodes are connected")

    api.gateway.playbook_responder = offline
    deterministic = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "deterministic"},
        headers=bearer(token),
    )
    assert deterministic.status_code == 201
    det_data = deterministic.json()["data"]
    assert det_data["result"] == RetestResult.ERROR.value
    assert det_data["token_cost"] == 0
    assert "playbook execution failed" in det_data["reason"]

    api.router.push(
        "VERIFIER",
        {
            "confirmed": True, "confidence": 0.9, "title": "still bad",
            "vuln_class": "IDOR", "severity": "HIGH",
            "description_md": "still reproducible", "remediation_md": "fix ownership check",
        },
    )
    auto = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "auto"},
        headers=bearer(token),
    )
    assert auto.status_code == 201, auto.text
    auto_data = auto.json()["data"]
    assert auto_data["execution_mode"] == RetestExecutionMode.AI_ADAPTIVE_FALLBACK.value
    assert auto_data["result"] == RetestResult.STILL_VULNERABLE.value
    assert auto_data["token_cost"] == 14
    assert len(api.router.requests_for("VERIFIER")) == 1


async def test_retest_without_playbook_or_capsule(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(
        db_session, ws_id, eid, with_capsule=False, with_playbook=False
    )
    deterministic = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "deterministic"},
        headers=bearer(token),
    )
    assert deterministic.status_code == 201
    assert deterministic.json()["data"]["result"] == "INCONCLUSIVE"
    assert "no compiled playbook" in deterministic.json()["data"]["reason"]
    assert api.gateway.playbook_calls == []

    ai = await client.post(
        f"/api/v1/findings/{finding_id}/retests",
        json={"mode": "ai"},
        headers=bearer(token),
    )
    assert ai.status_code == 201
    assert ai.json()["data"]["result"] == "INCONCLUSIVE"
    assert ai.json()["data"]["token_cost"] == 0
    assert "no HTTP evidence capsule" in ai.json()["data"]["reason"]
    assert api.gateway.replay_calls == []


async def test_retest_rbac(api: SimpleNamespace, db_session: Any) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    finding_id = await _seed_finding(db_session, ws_id, eid, with_playbook=True)
    url = f"/api/v1/findings/{finding_id}/retests"

    anonymous = await client.post(url, json={"mode": "auto"})
    assert anonymous.status_code == 401

    outsider_token, _ = await register(client, "retest-outsider@example.com")
    outsider = await client.post(url, json={"mode": "auto"}, headers=bearer(outsider_token))
    assert outsider.status_code == 404

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "retest-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied = await client.post(url, json={"mode": "auto"}, headers=bearer(auditor_token))
    assert denied.status_code == 403
    allowed_history = await client.get(url, headers=bearer(auditor_token))
    assert allowed_history.status_code == 200
    assert allowed_history.json()["data"] == []
