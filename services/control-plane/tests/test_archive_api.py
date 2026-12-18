"""API tests for sanitized .nmx archive export and restore."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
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
    CheckpointNodeType,
    EngagementStatus,
    EvidenceCapsuleType,
    FindingStatus,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    Severity,
)
from app.domain.models.asset import Asset
from app.domain.models.engagement import CheckpointNode, Engagement, SideQuestion
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.domain.models.identity import Workspace
from app.infra.evidence_store import create_evidence_store, evidence_object_key
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_user_and_join, create_workspace, register

SECRET_AUTH = "super-secret-token-xyz"
SECRET_API_KEY = "sk-1234567890archivekey"
SECRET_VARIABLE = "hunter2-password"
SECRET_DESCRIPTION = "Bearer leaking-token-abc123"


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    engine = make_test_engine(ScriptedRouter(), FakeGateway())
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine)


async def _setup_workspace(client: AsyncClient, email: str, name: str) -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, name)
    return token, workspace["id"]


async def _seed_engagement_graph(
    db_session: Any, engine_settings: Settings, ws_id: str, eid: str
) -> dict[str, Any]:
    ws_uuid = uuid.UUID(ws_id)
    eng_uuid = uuid.UUID(eid)
    blob = b"fake-gzip-capsule-bytes-for-archive-testing"
    blob_sha = hashlib.sha256(blob).hexdigest()
    object_key = evidence_object_key(eid, "ev-1")
    store = create_evidence_store(engine_settings)
    await store.put(object_key, blob, "application/gzip+http", blob_sha)

    asset = Asset(
        workspace_id=ws_uuid,
        asset_type=AssetType.WEB_APP,
        identifier="http://orders.target.test",
        normalized_host="orders.target.test",
        source=AssetSource.DISCOVERED,
        tech_stack=["fastapi", "postgres"],
        tags=["external", "pii"],
        custom_attrs={
            "api_key": SECRET_API_KEY,
            "note": "header Authorization: Bearer " + SECRET_AUTH,
        },
        risk_score=8.2,
    )
    db_session.add(asset)
    await db_session.flush()

    root = CheckpointNode(
        engagement_id=eng_uuid,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={"active_goals": ["find IDOR"], "working_memory_summary": "start"},
        payload={"root": True},
    )
    db_session.add(root)
    await db_session.flush()
    child = CheckpointNode(
        engagement_id=eng_uuid,
        parent_id=root.id,
        branch_name="main",
        node_type=CheckpointNodeType.TOOL_CALL,
        state_snapshot={"active_goals": ["find IDOR"], "working_memory_summary": "probe"},
        payload={
            "tool": "replay_http",
            "arguments": {
                "method": "GET",
                "url": "http://orders.target.test/api/orders/10086",
                "headers": {"Authorization": "Bearer " + SECRET_AUTH},
            },
            "result": {"status_code": 200},
        },
    )
    db_session.add(child)
    await db_session.flush()

    finding = Finding(
        workspace_id=ws_uuid,
        engagement_id=eng_uuid,
        asset_id=asset.id,
        checkpoint_node_id=child.id,
        fingerprint="f" * 64,
        title="Order detail IDOR leaks owner phone",
        vuln_class="IDOR",
        severity=Severity.HIGH,
        cvss_score=8.1,
        status=FindingStatus.CONFIRMED,
        description_md=f"Response leaked owner_phone. Request used {SECRET_DESCRIPTION}",
        remediation_md="Enforce object ownership checks",
    )
    db_session.add(finding)
    await db_session.flush()

    capsule = EvidenceCapsule(
        finding_id=finding.id,
        capsule_type=EvidenceCapsuleType.HTTP_TRAFFIC,
        s3_object_key=object_key,
        sha256_checksum=blob_sha,
        summary_meta={
            "request": {
                "method": "GET",
                "url": "http://orders.target.test/api/orders/10086",
                "headers": {
                    "Authorization": "Bearer " + SECRET_AUTH,
                    "Cookie": "session=" + SECRET_VARIABLE,
                    "X-Trace": "trace-ok",
                },
                "body": f"password={SECRET_VARIABLE}",
            },
            "assertions": {"status_code": 200, "jsonpath_exists": "$.data.owner_phone"},
            "variables": {"password": SECRET_VARIABLE},
        },
    )
    db_session.add(capsule)
    await db_session.flush()

    playbook = Playbook(
        workspace_id=ws_uuid,
        finding_id=finding.id,
        format=PlaybookFormat.NEMESIS_YAML,
        script_content="version: '1.0'\nid: pb-idor\nsteps: []\n",
        version=3,
        is_verified=True,
        last_run_status=RetestResult.STILL_VULNERABLE,
    )
    db_session.add(playbook)
    await db_session.flush()

    retest = RetestRun(
        finding_id=finding.id,
        playbook_id=playbook.id,
        execution_mode=RetestExecutionMode.DETERMINISTIC_PLAYBOOK,
        result=RetestResult.STILL_VULNERABLE,
        token_cost=0,
        evidence_capsule_id=capsule.id,
    )
    db_session.add(retest)
    db_session.add(
        SideQuestion(
            workspace_id=ws_uuid,
            engagement_id=eng_uuid,
            checkpoint_node_id=child.id,
            question_md="Is owner_phone sensitive PII?",
            answer_md="Yes, phone numbers are PII.",
        )
    )
    await db_session.commit()
    return {
        "blob_sha": blob_sha,
        "object_key": object_key,
        "asset_id": asset.id,
        "finding_id": finding.id,
        "playbook_id": playbook.id,
        "root_id": root.id,
        "child_id": child.id,
    }


def _all_zip_bytes_by_name(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


async def test_archive_export_is_sanitized_and_restorable(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id = await _setup_workspace(client, "archive-owner@example.com", "Archive WS")
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={"name": "Orders IDOR Campaign", "operation_mode": "ACTIVE_VERIFY"},
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    eid = created.json()["data"]["id"]
    seeded = await _seed_engagement_graph(db_session, api.engine.settings, ws_id, eid)

    response = await client.post(
        f"/api/v1/engagements/{eid}/archive", headers=bearer(token)
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    disposition = response.headers["content-disposition"]
    assert f'filename="nemesisx-engagement-{eid}.nmx"' in disposition
    content = response.content
    assert response.headers["x-archive-sha256"] == hashlib.sha256(content).hexdigest()

    files = _all_zip_bytes_by_name(content)
    assert "manifest.json" in files
    for expected in (
        "data/engagement.json",
        "data/assets.json",
        "data/checkpoints.json",
        "data/findings.json",
        "data/evidence_capsules.json",
        "data/playbooks.json",
        "data/retest_runs.json",
        "data/side_questions.json",
    ):
        assert expected in files, expected
    assert f"blobs/{seeded['blob_sha']}" in files
    assert files[f"blobs/{seeded['blob_sha']}"] == b"fake-gzip-capsule-bytes-for-archive-testing"

    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == "nemesisx-archive/1"
    assert manifest["engagement_id"] == eid
    assert manifest["workspace"]["id"] == ws_id
    assert manifest["counts"]["findings"] == 1
    assert manifest["counts"]["checkpoints"] == 2
    assert manifest["counts"]["blobs"] == 1
    listed_names = {entry["path"] for entry in manifest["files"]}
    assert f"blobs/{seeded['blob_sha']}" in listed_names
    for entry in manifest["files"]:
        raw = files[entry["path"]]
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        assert entry["size"] == len(raw)

    # No secret value may survive anywhere in the text payloads.
    combined = b"".join(
        value for name, value in files.items() if name != f"blobs/{seeded['blob_sha']}"
    ).decode("utf-8")
    for secret in (SECRET_AUTH, SECRET_API_KEY, SECRET_VARIABLE, "leaking-token-abc123"):
        assert secret not in combined, secret
    assert "[REDACTED]" in combined
    capsule_meta = json.loads(files["data/evidence_capsules.json"])[0]["summary_meta"]
    assert capsule_meta["request"]["headers"]["Authorization"] == "[REDACTED]"
    assert capsule_meta["request"]["headers"]["Cookie"] == "[REDACTED]"
    assert capsule_meta["request"]["headers"]["X-Trace"] == "trace-ok"
    finding_doc = json.loads(files["data/findings.json"])[0]
    assert "leaking-token-abc123" not in finding_doc["description_md"]

    # Auditor (evidence:export_raw) can export too; outsiders cannot see it.
    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "archive-auditor@example.com", "SECURITY_AUDITOR"
    )
    auditor_export = await client.post(
        f"/api/v1/engagements/{eid}/archive", headers=bearer(auditor_token)
    )
    assert auditor_export.status_code == 200
    outsider_token, _ = await register(client, "archive-outsider@example.com")
    outsider = await client.post(
        f"/api/v1/engagements/{eid}/archive", headers=bearer(outsider_token)
    )
    assert outsider.status_code == 404
    anonymous = await client.post(f"/api/v1/engagements/{eid}/archive")
    assert anonymous.status_code == 401

    # ---- restore into a second workspace ----
    ws2_token, ws2_id = await _setup_workspace(client, "restore-owner@example.com", "Restore WS")
    restore_url = f"/api/v1/workspaces/{ws2_id}/archives/restore"
    restored = await client.post(
        restore_url,
        content=content,
        headers={**bearer(ws2_token), "Content-Type": "application/zip"},
    )
    assert restored.status_code == 200, restored.text
    restored_data = restored.json()["data"]
    new_eid = restored_data["engagement_id"]
    assert new_eid != eid
    assert "restored" in restored_data["name"]
    assert restored_data["findings"] == 1
    assert restored_data["checkpoints"] == 2
    assert restored_data["assets"] == 1
    assert restored_data["evidence_capsules"] == 1
    assert restored_data["playbooks"] == 1
    assert restored_data["side_questions"] == 1
    assert restored_data["retests"] >= 1
    assert restored_data["blobs"] == 1

    new_engagement = await db_session.get(Engagement, uuid.UUID(new_eid))
    assert new_engagement is not None
    assert new_engagement.workspace_id == uuid.UUID(ws2_id)
    assert new_engagement.status is EngagementStatus.DRAFT

    ws2_findings = (
        (
            await db_session.execute(
                select(Finding).where(Finding.workspace_id == uuid.UUID(ws2_id))
            )
        )
        .scalars()
        .all()
    )
    assert len(ws2_findings) == 1
    restored_finding = ws2_findings[0]
    assert restored_finding.fingerprint == "f" * 64
    assert restored_finding.asset_id != seeded["asset_id"]
    assert restored_finding.engagement_id == uuid.UUID(new_eid)
    assert restored_finding.description_md is not None
    assert "leaking-token-abc123" not in restored_finding.description_md
    restored_asset = await db_session.get(Asset, restored_finding.asset_id)
    assert restored_asset is not None
    assert restored_asset.workspace_id == uuid.UUID(ws2_id)
    assert restored_asset.custom_attrs["api_key"] == "[REDACTED]"
    assert restored_asset.tech_stack == ["fastapi", "postgres"]

    restored_nodes = (
        (
            await db_session.execute(
                select(CheckpointNode)
                .where(CheckpointNode.engagement_id == uuid.UUID(new_eid))
                .order_by(CheckpointNode.created_at.asc(), CheckpointNode.id.asc())
            )
        )
        .scalars()
        .all()
    )
    assert len(restored_nodes) == 2
    restored_root = next(node for node in restored_nodes if node.parent_id is None)
    restored_child = next(node for node in restored_nodes if node.parent_id is not None)
    assert restored_child.parent_id == restored_root.id
    assert restored_child.payload["arguments"]["headers"]["Authorization"] == "[REDACTED]"

    restored_capsule = await db_session.scalar(
        select(EvidenceCapsule).where(EvidenceCapsule.finding_id == restored_finding.id)
    )
    assert restored_capsule is not None
    assert restored_capsule.summary_meta["request"]["headers"]["X-Trace"] == "trace-ok"
    assert restored_capsule.summary_meta["request"]["headers"]["Authorization"] == "[REDACTED]"
    # Restored blobs are written to the configured EvidenceStore and capsule keys updated.
    assert restored_capsule.s3_object_key.startswith(f"{new_eid}/")
    assert restored_capsule.s3_object_key != seeded["object_key"]
    store = create_evidence_store(api.engine.settings)
    persisted = await store.get(restored_capsule.s3_object_key)
    assert persisted == b"fake-gzip-capsule-bytes-for-archive-testing"
    restored_playbook = await db_session.scalar(
        select(Playbook).where(Playbook.finding_id == restored_finding.id)
    )
    assert restored_playbook is not None
    assert restored_playbook.version == 3
    assert "pb-idor" in restored_playbook.script_content

    # Restoring the same archive again dedupes by fingerprint/asset identity.
    again = await client.post(
        restore_url,
        content=content,
        headers={**bearer(ws2_token), "Content-Type": "application/zip"},
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["engagement_id"] != new_eid
    ws2_finding_count = await db_session.scalar(
        select(func.count())
        .select_from(Finding)
        .where(Finding.workspace_id == uuid.UUID(ws2_id))
    )
    ws2_asset_count = await db_session.scalar(
        select(func.count())
        .select_from(Asset)
        .where(Asset.workspace_id == uuid.UUID(ws2_id))
    )
    ws2_playbook_count = await db_session.scalar(
        select(func.count())
        .select_from(Playbook)
        .where(Playbook.workspace_id == uuid.UUID(ws2_id))
    )
    assert ws2_finding_count == 1
    assert ws2_asset_count == 1
    assert ws2_playbook_count == 1


async def test_archive_restore_rejects_invalid_and_tampered_payloads(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id = await _setup_workspace(client, "archive-owner2@example.com", "Archive WS 2")
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={"name": "Export Me"},
        headers=bearer(token),
    )
    assert created.status_code == 201
    eid = created.json()["data"]["id"]
    await _seed_engagement_graph(db_session, api.engine.settings, ws_id, eid)
    exported = await client.post(f"/api/v1/engagements/{eid}/archive", headers=bearer(token))
    assert exported.status_code == 200

    ws2_token, ws2_id = await _setup_workspace(client, "restore-owner2@example.com", "Restore WS 2")
    url = f"/api/v1/workspaces/{ws2_id}/archives/restore"
    headers = {**bearer(ws2_token), "Content-Type": "application/zip"}

    garbage = await client.post(url, content=b"this is not a zip archive", headers=headers)
    assert garbage.status_code == 400
    assert garbage.json()["code"] == "bad_request"
    assert "invalid archive" in garbage.json()["detail"]

    empty = await client.post(url, content=b"", headers=headers)
    assert empty.status_code == 400

    with zipfile.ZipFile(io.BytesIO(exported.content)) as original:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as tampered:
            for name in original.namelist():
                data = original.read(name)
                if name == "data/findings.json":
                    data = data.replace(b"IDOR", b"XXXX")
                tampered.writestr(name, data)
    corrupted = await client.post(url, content=buffer.getvalue(), headers=headers)
    assert corrupted.status_code == 400
    assert "invalid archive" in corrupted.json()["detail"]

    # Authorization: auditor cannot restore; non-member gets 404.
    auditor_token, _ = await create_user_and_join(
        client, ws2_token, ws2_id, "archive-auditor2@example.com", "SECURITY_AUDITOR"
    )
    denied = await client.post(
        url,
        content=exported.content,
        headers={**bearer(auditor_token), "Content-Type": "application/zip"},
    )
    assert denied.status_code == 403
    outsider_token, _ = await register(client, "archive-outsider2@example.com")
    outsider = await client.post(
        url,
        content=exported.content,
        headers={**bearer(outsider_token), "Content-Type": "application/zip"},
    )
    assert outsider.status_code == 404
    anonymous = await client.post(
        url, content=exported.content, headers={"Content-Type": "application/zip"}
    )
    assert anonymous.status_code == 401
    workspace_row = await db_session.get(Workspace, uuid.UUID(ws2_id))
    assert workspace_row is not None
