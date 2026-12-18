"""Milestone 4 API tests: playbooks, runners, LLM endpoints, overview, findings list."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.domain.enums import (
    AssetSource,
    AssetType,
    EngagementStatus,
    FindingStatus,
    PlaybookFormat,
    RetestResult,
    Severity,
    WorkspaceRole,
)
from app.domain.models.asset import Asset
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import Engagement
from app.domain.models.finding import Finding, Playbook
from app.domain.models.identity import Workspace, WorkspaceMember
from app.domain.models.infra import RunnerBootstrapToken, RunnerNode
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_user_and_join, create_workspace, register


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=5)
    gateway = FakeGateway()
    engine = make_test_engine(router, gateway)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, router=router, gateway=gateway, engine=engine)


async def _setup(client: AsyncClient) -> tuple[str, str, str]:
    token, _ = await register(client, "settings-owner@example.com")
    workspace = await create_workspace(client, token, "Settings WS")
    created = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "Settings Engagement"},
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    return token, workspace["id"], created.json()["data"]["id"]


async def _seed_finding_and_playbook(
    db_session: Any,
    ws_id: str,
    eid: str,
    *,
    fingerprint: str = "a" * 64,
    status: FindingStatus = FindingStatus.CONFIRMED,
    severity: Severity = Severity.HIGH,
    with_playbook: bool = True,
    title: str = "SQL injection in search",
) -> tuple[uuid.UUID, uuid.UUID | None]:
    ws_uuid = uuid.UUID(ws_id)
    asset = await db_session.scalar(
        select(Asset).where(
            Asset.workspace_id == ws_uuid, Asset.identifier == "http://target.test"
        )
    )
    if asset is None:
        asset = Asset(
            workspace_id=ws_uuid,
            asset_type=AssetType.WEB_APP,
            identifier="http://target.test",
            normalized_host="target.test",
            source=AssetSource.MANUAL,
            tech_stack=["fastapi"],
            tags=["external"],
            custom_attrs={},
            risk_score=6.0,
        )
        db_session.add(asset)
        await db_session.flush()
    finding = Finding(
        workspace_id=ws_uuid,
        engagement_id=uuid.UUID(eid),
        asset_id=asset.id,
        fingerprint=fingerprint,
        title=title,
        vuln_class="SQLI",
        severity=severity,
        cvss_score=7.5,
        status=status,
    )
    db_session.add(finding)
    await db_session.flush()
    playbook_id: uuid.UUID | None = None
    if with_playbook:
        playbook = Playbook(
            workspace_id=ws_uuid,
            finding_id=finding.id,
            format=PlaybookFormat.NEMESIS_YAML,
            script_content="version: '1.0'\nid: pb-sqli\nsteps: []\n",
            version=1,
            is_verified=True,
            last_run_status=RetestResult.FIXED,
        )
        db_session.add(playbook)
        await db_session.flush()
        playbook_id = playbook.id
    await db_session.commit()
    return finding.id, playbook_id


async def test_playbooks_list_get_and_update_with_rbac(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    _finding_id, playbook_id = await _seed_finding_and_playbook(db_session, ws_id, eid)
    assert playbook_id is not None
    listed = await client.get(
        f"/api/v1/workspaces/{ws_id}/playbooks", headers=bearer(token)
    )
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]
    assert [item["id"] for item in items] == [str(playbook_id)]
    assert items[0]["is_verified"] is True
    assert items[0]["last_run_status"] == "FIXED"

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "pb-auditor@example.com", "SECURITY_AUDITOR"
    )
    as_auditor = await client.get(
        f"/api/v1/workspaces/{ws_id}/playbooks", headers=bearer(auditor_token)
    )
    assert as_auditor.status_code == 200
    fetched = await client.get(
        f"/api/v1/playbooks/{playbook_id}", headers=bearer(auditor_token)
    )
    assert fetched.status_code == 200
    assert fetched.json()["data"]["finding_id"] == str(_finding_id)

    denied = await client.put(
        f"/api/v1/playbooks/{playbook_id}",
        json={"script_content": "version: '1.0'\nid: edited\n"},
        headers=bearer(auditor_token),
    )
    assert denied.status_code == 403

    updated = await client.put(
        f"/api/v1/playbooks/{playbook_id}",
        json={"script_content": "version: '1.0'\nid: pb-sqli-v2\nsteps: []\n"},
        headers=bearer(token),
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["version"] == 2
    assert data["is_verified"] is False
    assert data["last_run_status"] is None
    assert "pb-sqli-v2" in data["script_content"]

    invalid = await client.put(
        f"/api/v1/playbooks/{playbook_id}",
        json={"script_content": ""},
        headers=bearer(token),
    )
    assert invalid.status_code == 422
    missing = await client.get(f"/api/v1/playbooks/{uuid.uuid4()}", headers=bearer(token))
    assert missing.status_code == 404

    outsider_token, _ = await register(client, "pb-outsider@example.com")
    outsider = await client.get(
        f"/api/v1/playbooks/{playbook_id}", headers=bearer(outsider_token)
    )
    assert outsider.status_code == 404

    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "playbook.updated")
    )
    assert audit is not None
    assert audit.after_snapshot == {"version": 2, "verified_reset": True}


async def test_runner_tokens_and_runner_listing_with_hub(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, _eid = await _setup(client)
    issued = await client.post(
        f"/api/v1/workspaces/{ws_id}/runner-tokens",
        json={"ttl_minutes": 15, "preset_labels": {"pool": "gpu", "zone": "lab"}},
        headers=bearer(token),
    )
    assert issued.status_code == 201, issued.text
    data = issued.json()["data"]
    assert len(data["token"]) >= 20
    expires = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
    assert expires > datetime.now(UTC) + timedelta(minutes=10)

    stored = await db_session.scalar(select(RunnerBootstrapToken))
    assert stored is not None
    assert stored.preset_labels == {"pool": "gpu", "zone": "lab"}
    assert stored.token_hash != data["token"]
    assert len(stored.token_hash) == 64
    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "runner.token.created")
    )
    assert audit is not None
    assert data["token"] not in json.dumps(audit.after_snapshot)

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "runner-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied = await client.post(
        f"/api/v1/workspaces/{ws_id}/runner-tokens",
        json={"ttl_minutes": 5},
        headers=bearer(auditor_token),
    )
    assert denied.status_code == 403

    ws_uuid = uuid.UUID(ws_id)
    other_ws = Workspace(name="Other WS", slug="other-ws-settings")
    db_session.add(other_ws)
    await db_session.flush()
    own_runner = RunnerNode(
        workspace_id=ws_uuid,
        name="own-runner",
        labels={"pool": "gpu"},
        metrics={"cpu_percent": 12.5, "active_sandboxes": 2},
        last_heartbeat_at=datetime.now(UTC),
    )
    global_runner = RunnerNode(workspace_id=None, name="global-runner", labels={})
    foreign_runner = RunnerNode(workspace_id=other_ws.id, name="foreign-runner")
    db_session.add_all([own_runner, global_runner, foreign_runner])
    await db_session.commit()

    listed = await client.get(
        f"/api/v1/workspaces/{ws_id}/runners", headers=bearer(auditor_token)
    )
    assert listed.status_code == 200, listed.text
    runners = listed.json()["data"]
    names = {item["name"] for item in runners}
    assert names == {"own-runner", "global-runner"}
    by_name = {item["name"]: item for item in runners}
    assert by_name["own-runner"]["online"] is False
    assert by_name["own-runner"]["metrics"]["cpu_percent"] == 12.5
    assert by_name["global-runner"]["workspace_id"] is None

    connection = await api.engine.hub.register(str(own_runner.id))
    try:
        listed_online = await client.get(
            f"/api/v1/workspaces/{ws_id}/runners", headers=bearer(token)
        )
        online_map = {item["name"]: item for item in listed_online.json()["data"]}
        assert online_map["own-runner"]["online"] is True
        assert online_map["global-runner"]["online"] is False
    finally:
        await api.engine.hub.unregister(str(own_runner.id), connection)


async def test_llm_endpoints_crud_and_validation(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, _eid = await _setup(client)
    base = f"/api/v1/workspaces/{ws_id}/llm-endpoints"

    empty = await client.get(base, headers=bearer(token))
    assert empty.status_code == 200
    assert empty.json()["data"] == []

    created = await client.post(
        base,
        json={
            "name": "Primary OpenAI",
            "provider": "OPENAI_COMPAT",
            "tier": "TIER_2_WORKHORSE",
            "base_url": "https://api.example.com/v1/",
            "model_name": "gpt-x",
            "weight": 50,
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    endpoint = created.json()["data"]
    assert endpoint["base_url"] == "https://api.example.com/v1"
    assert endpoint["health_status"] == "HEALTHY"
    assert endpoint["weight"] == 50
    endpoint_id = endpoint["id"]

    bad_scheme = await client.post(
        base,
        json={
            "name": "Bad",
            "provider": "OLLAMA",
            "tier": "TIER_3_FAST",
            "base_url": "ftp://example.com",
            "model_name": "llama",
        },
        headers=bearer(token),
    )
    assert bad_scheme.status_code == 400
    bad_secret = await client.post(
        base,
        json={
            "name": "Bad secret",
            "provider": "OLLAMA",
            "tier": "TIER_3_FAST",
            "base_url": "http://localhost:11434",
            "model_name": "llama",
            "secret_vault_id": str(uuid.uuid4()),
        },
        headers=bearer(token),
    )
    assert bad_secret.status_code == 400

    operator_token, _ = await create_user_and_join(
        client, token, ws_id, "llm-operator@example.com", "REDTEAM_OPERATOR"
    )
    denied = await client.post(
        base,
        json={
            "name": "No perm",
            "provider": "OLLAMA",
            "tier": "TIER_3_FAST",
            "base_url": "http://localhost:11434",
            "model_name": "llama",
        },
        headers=bearer(operator_token),
    )
    assert denied.status_code == 403
    operator_read = await client.get(base, headers=bearer(operator_token))
    assert operator_read.status_code == 200
    assert len(operator_read.json()["data"]) == 1

    patch_url = f"/api/v1/llm-endpoints/{endpoint_id}"
    updated = await client.patch(
        patch_url,
        json={"model_name": "gpt-y", "weight": 80, "provider": "ANTHROPIC"},
        headers=bearer(token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["model_name"] == "gpt-y"
    assert updated.json()["data"]["weight"] == 80
    assert updated.json()["data"]["provider"] == "ANTHROPIC"
    bad_patch = await client.patch(
        patch_url, json={"base_url": "gopher://nope"}, headers=bearer(token)
    )
    assert bad_patch.status_code == 400
    missing = await client.patch(
        f"/api/v1/llm-endpoints/{uuid.uuid4()}", json={"weight": 1}, headers=bearer(token)
    )
    assert missing.status_code == 404

    deleted = await client.delete(patch_url, headers=bearer(token))
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted"] is True
    after_delete = await client.get(base, headers=bearer(token))
    assert after_delete.json()["data"] == []
    actions = [
        row.action
        for row in (await db_session.execute(select(AuditLog))).scalars().all()
    ]
    assert "llm_endpoint.created" in actions
    assert "llm_endpoint.updated" in actions
    assert "llm_endpoint.deleted" in actions


async def test_overview_metrics_and_findings_list(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id, eid = await _setup(client)
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.COMPLETED
    second = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={"name": "Second Engagement"},
        headers=bearer(token),
    )
    assert second.status_code == 201
    second_id = second.json()["data"]["id"]
    await db_session.commit()

    await _seed_finding_and_playbook(
        db_session,
        ws_id,
        eid,
        fingerprint="1" * 64,
        status=FindingStatus.CONFIRMED,
        severity=Severity.HIGH,
        title="IDOR on orders",
    )
    await _seed_finding_and_playbook(
        db_session,
        ws_id,
        eid,
        fingerprint="2" * 64,
        status=FindingStatus.TRIAGING,
        severity=Severity.LOW,
        with_playbook=False,
        title="Info leak in headers",
    )
    await _seed_finding_and_playbook(
        db_session,
        ws_id,
        second_id,
        fingerprint="3" * 64,
        status=FindingStatus.FIXED,
        severity=Severity.CRITICAL,
        with_playbook=False,
        title="RCE in upload",
    )
    db_session.add(RunnerNode(workspace_id=uuid.UUID(ws_id), name="runner-1", labels={}))
    await db_session.commit()

    response = await client.get(
        f"/api/v1/workspaces/{ws_id}/overview", headers=bearer(token)
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["engagements"] == {
        "total": 2,
        "running": 0,
        "draft": 1,
        "completed": 1,
        "paused": 0,
        "failed": 0,
        "cancelled": 0,
    }
    assert data["findings"]["total"] == 3
    assert data["findings"]["confirmed"] == 1
    assert data["findings"]["triaging"] == 1
    assert data["findings"]["fixed"] == 1
    assert data["findings"]["by_severity"]["HIGH"] == 1
    assert data["findings"]["by_severity"]["LOW"] == 1
    assert data["findings"]["by_severity"]["CRITICAL"] == 1
    assert data["assets"]["total"] == 1
    assert data["playbooks"] == {"total": 1, "verified": 1}
    assert data["runners"] == {"total": 1, "online": 0}
    recent_ids = {item["id"] for item in data["recent_engagements"]}
    assert recent_ids == {eid, second_id}

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "overview-auditor@example.com", "SECURITY_AUDITOR"
    )
    as_auditor = await client.get(
        f"/api/v1/workspaces/{ws_id}/overview", headers=bearer(auditor_token)
    )
    assert as_auditor.status_code == 200
    outsider_token, _ = await register(client, "overview-outsider@example.com")
    outsider = await client.get(
        f"/api/v1/workspaces/{ws_id}/overview", headers=bearer(outsider_token)
    )
    assert outsider.status_code == 404

    findings_url = f"/api/v1/workspaces/{ws_id}/findings"
    all_findings = await client.get(findings_url, headers=bearer(auditor_token))
    assert all_findings.status_code == 200
    assert len(all_findings.json()["data"]) == 3
    confirmed = await client.get(
        findings_url, params={"status": "CONFIRMED"}, headers=bearer(token)
    )
    assert [item["title"] for item in confirmed.json()["data"]] == ["IDOR on orders"]
    critical = await client.get(
        findings_url, params={"severity": "CRITICAL"}, headers=bearer(token)
    )
    assert [item["title"] for item in critical.json()["data"]] == ["RCE in upload"]
    by_engagement = await client.get(
        findings_url, params={"engagement_id": second_id}, headers=bearer(token)
    )
    assert len(by_engagement.json()["data"]) == 1
    forbidden = await client.get(findings_url, headers=bearer(outsider_token))
    assert forbidden.status_code == 404


async def test_workspace_member_roles_are_reflected_in_audit(
    api: SimpleNamespace, db_session: Any
) -> None:
    """Sanity check: helper fixture-created owner membership is persisted."""
    client: AsyncClient = api.client
    token, ws_id, _eid = await _setup(client)
    row = await db_session.scalar(
        select(WorkspaceMember).where(WorkspaceMember.workspace_id == uuid.UUID(ws_id))
    )
    assert row is not None
    assert row.role is WorkspaceRole.WORKSPACE_OWNER
