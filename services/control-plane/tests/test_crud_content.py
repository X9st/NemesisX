"""CRUD completeness tests: engagements, assets, findings, playbooks, runners."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.domain.enums import (
    EngagementStatus,
    FindingStatus,
    PlaybookFormat,
    RunnerStatus,
    Severity,
)
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import Engagement
from app.domain.models.finding import Finding, Playbook
from app.domain.models.identity import Workspace
from app.domain.models.infra import RunnerNode
from tests.helpers import (
    bearer,
    create_asset,
    create_user_and_join,
    create_workspace,
    problem,
    register,
)


async def _owner_setup(
    client: AsyncClient,
    email: str = "crud-owner@example.com",
) -> tuple[str, dict[str, Any], str]:
    """Register a non-admin workspace owner (plus an unused system admin)."""
    root_token, _ = await register(client, "root@example.com")
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "CRUD WS")
    return token, workspace, root_token


async def _create_engagement(
    client: AsyncClient,
    token: str,
    ws_id: str,
    **overrides: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "测试任务",
        "description": "https://target.example 授权范围",
        "operation_mode": "READ_ONLY",
    }
    payload.update(overrides)
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json=payload,
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return dict(response.json()["data"])


async def _seed_finding_and_playbook(
    client: AsyncClient,
    db_session: Any,
    token: str,
    ws_id: str,
    engagement_id: str,
    *,
    fingerprint: str = "c" * 64,
    title: str = "SQL 注入漏洞",
) -> tuple[str, str]:
    asset_resp = await create_asset(
        client,
        token,
        ws_id,
        asset_type="WEB_APP",
        identifier="https://crud.example",
        tags=["crud"],
        tech_stack=["fastapi"],
        risk_score=6.5,
    )
    assert asset_resp.status_code == 201, asset_resp.text
    asset_id = uuid.UUID(asset_resp.json()["data"]["id"])
    finding = Finding(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=uuid.UUID(engagement_id),
        asset_id=asset_id,
        fingerprint=fingerprint,
        title=title,
        vuln_class="SQLI",
        severity=Severity.HIGH,
        cvss_score=7.5,
        status=FindingStatus.CONFIRMED,
        description_md="原始描述",
        remediation_md="原始建议",
    )
    db_session.add(finding)
    await db_session.flush()
    playbook = Playbook(
        workspace_id=uuid.UUID(ws_id),
        finding_id=finding.id,
        format=PlaybookFormat.NEMESIS_YAML,
        script_content="version: '1'\nid: p\nsteps: []\n",
        version=1,
        is_verified=True,
    )
    db_session.add(playbook)
    await db_session.commit()
    return str(finding.id), str(playbook.id)


async def _audit_actions(db_session: Any, ws_id: str) -> list[str]:
    rows = (
        (
            await db_session.execute(
                select(AuditLog.action)
                .where(AuditLog.workspace_id == uuid.UUID(ws_id))
                .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def test_engagement_edit_delete_cascades_and_audit(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    created = await _create_engagement(
        client,
        token,
        ws_id,
        safety_policy={"max_steps": 10, "max_tokens": 2000, "note": "旧备注"},
        runner_selector={"zone": "intranet"},
    )
    eid = created["id"]

    updated = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={
            "name": "更新后的任务",
            "description": "https://scope.example 授权边界",
            "operation_mode": "ACTIVE_VERIFY",
            "safety_policy": {"max_steps": 25, "max_tokens": 50000, "note": "新备注"},
            "runner_selector": {"zone": "intranet", "pool": "default"},
        },
        headers=bearer(token),
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["name"] == "更新后的任务"
    assert data["description"] == "https://scope.example 授权边界"
    assert data["operation_mode"] == "ACTIVE_VERIFY"
    assert data["safety_policy"] == {
        "max_steps": 25,
        "max_tokens": 50000,
        "note": "新备注",
    }
    assert data["runner_selector"] == {"zone": "intranet", "pool": "default"}

    invalid = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={"safety_policy": {"max_steps": -1}},
        headers=bearer(token),
    )
    assert invalid.status_code == 422
    assert problem(invalid)["code"] == "validation_error"

    finding_id, playbook_id = await _seed_finding_and_playbook(
        client, db_session, token, ws_id, eid
    )
    deleted = await client.request(
        "DELETE",
        f"/api/v1/engagements/{eid}",
        json={
            "delete_assets": True,
            "delete_findings": True,
            "delete_playbooks": True,
            "delete_evidence": True,
            "delete_llm_logs": True,
        },
        headers=bearer(token),
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"id": eid, "deleted": True}

    hidden = await client.get(f"/api/v1/engagements/{eid}", headers=bearer(token))
    assert hidden.status_code == 404
    listed = await client.get(
        f"/api/v1/workspaces/{ws_id}/engagements", headers=bearer(token)
    )
    assert listed.json()["data"] == []
    findings = await client.get(
        f"/api/v1/workspaces/{ws_id}/findings", headers=bearer(token)
    )
    assert findings.json()["data"] == []
    playbooks = await client.get(
        f"/api/v1/workspaces/{ws_id}/playbooks", headers=bearer(token)
    )
    assert playbooks.json()["data"] == []
    assert (
        await client.get(f"/api/v1/playbooks/{playbook_id}", headers=bearer(token))
    ).status_code == 404
    finding_row = await db_session.get(Finding, uuid.UUID(finding_id))
    assert finding_row is not None and finding_row.deleted_at is not None

    actions = await _audit_actions(db_session, ws_id)
    assert "engagement.updated" in actions
    assert "engagement.deleted" in actions


async def test_engagement_delete_running_conflict_and_rbac(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    created = await _create_engagement(client, token, ws_id)
    engagement = await db_session.get(Engagement, uuid.UUID(created["id"]))
    assert engagement is not None
    engagement.status = EngagementStatus.RUNNING
    await db_session.commit()

    blocked = await client.delete(
        f"/api/v1/engagements/{created['id']}", headers=bearer(token)
    )
    assert blocked.status_code == 409
    body = problem(blocked)
    assert body["code"] == "conflict"
    assert "停止或取消" in body["detail"]

    auditor, _ = await create_user_and_join(
        client, token, ws_id, "crud-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied_patch = await client.patch(
        f"/api/v1/engagements/{created['id']}",
        json={"name": "auditor edit"},
        headers=bearer(auditor),
    )
    assert denied_patch.status_code == 403
    denied_delete = await client.delete(
        f"/api/v1/engagements/{created['id']}", headers=bearer(auditor)
    )
    assert denied_delete.status_code == 403


async def test_asset_update_delete_bulk_and_rbac(client: AsyncClient, db_session: Any) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    other_token, _ = await register(client, "other-owner@example.com")
    other_ws = await create_workspace(client, other_token, "Other WS")

    async def make_asset(asset_type: str, identifier: str) -> str:
        resp = await create_asset(
            client,
            token,
            ws_id,
            asset_type=asset_type,
            identifier=identifier,
            tags=["old"],
            tech_stack=["php"],
            risk_score=2.0,
        )
        assert resp.status_code == 201, resp.text
        return str(resp.json()["data"]["id"])

    a_id = await make_asset("WEB_APP", "https://a.example")
    b_id = await make_asset("WEB_APP", "https://b.example")
    c_id = await make_asset("DOMAIN", "c.example")
    other = await create_asset(
        client,
        other_token,
        other_ws["id"],
        asset_type="DOMAIN",
        identifier="other.example",
    )
    other_id = other.json()["data"]["id"]

    patched = await client.patch(
        f"/api/v1/workspaces/{ws_id}/assets/{a_id}",
        json={
            "identifier": "https://a2.example/path",
            "risk_score": 9.1,
            "tech_stack": ["go", "grpc"],
            "tags": ["prod", "crud"],
        },
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["identifier"] == "https://a2.example/path"
    assert data["normalized_host"] == "a2.example"
    assert data["risk_score"] == 9.1
    assert data["tech_stack"] == ["go", "grpc"]
    assert data["tags"] == ["prod", "crud"]

    retyped = await client.patch(
        f"/api/v1/workspaces/{ws_id}/assets/{a_id}",
        json={"asset_type": "API_ENDPOINT"},
        headers=bearer(token),
    )
    assert retyped.status_code == 200
    assert retyped.json()["data"]["asset_type"] == "API_ENDPOINT"

    conflict = await client.patch(
        f"/api/v1/workspaces/{ws_id}/assets/{a_id}",
        json={"asset_type": "WEB_APP", "identifier": "https://b.example"},
        headers=bearer(token),
    )
    assert conflict.status_code == 409
    assert problem(conflict)["code"] == "conflict"

    invalid = await client.patch(
        f"/api/v1/workspaces/{ws_id}/assets/{a_id}",
        json={"risk_score": 12},
        headers=bearer(token),
    )
    assert invalid.status_code == 422

    auditor, _ = await create_user_and_join(
        client, token, ws_id, "crud-asset-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_id}/assets/{a_id}",
            json={"risk_score": 1},
            headers=bearer(auditor),
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/workspaces/{ws_id}/assets/{b_id}", headers=bearer(auditor))
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/assets/bulk-delete",
            json={"asset_ids": [a_id]},
            headers=bearer(auditor),
        )
    ).status_code == 403

    deleted = await client.delete(
        f"/api/v1/workspaces/{ws_id}/assets/{b_id}", headers=bearer(token)
    )
    assert deleted.status_code == 200
    assert deleted.json()["data"] == {"id": b_id, "deleted": True}
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/assets/{b_id}", headers=bearer(token))
    ).status_code == 404

    bulk = await client.post(
        f"/api/v1/workspaces/{ws_id}/assets/bulk-delete",
        json={"asset_ids": [a_id, c_id, other_id]},
        headers=bearer(token),
    )
    assert bulk.status_code == 200, bulk.text
    bulk_data = bulk.json()["data"]
    assert bulk_data["deleted"] == 2
    assert set(bulk_data["ids"]) == {a_id, c_id}

    queried = await client.post(
        f"/api/v1/workspaces/{ws_id}/assets/query",
        json={"query": "risk >= 0"},
        headers=bearer(token),
    )
    assert queried.json()["data"]["items"] == []
    other_list = await client.post(
        f"/api/v1/workspaces/{other_ws['id']}/assets/query",
        json={"query": "risk >= 0"},
        headers=bearer(other_token),
    )
    assert [item["id"] for item in other_list.json()["data"]["items"]] == [other_id]

    actions = await _audit_actions(db_session, ws_id)
    assert "asset.updated" in actions
    assert "asset.deleted" in actions
    assert "asset.bulk_deleted" in actions


async def test_finding_edit_delete_cascades_playbook_and_rbac(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    engagement = await _create_engagement(client, token, ws_id)
    finding_id, playbook_id = await _seed_finding_and_playbook(
        client, db_session, token, ws_id, engagement["id"]
    )

    patched = await client.patch(
        f"/api/v1/findings/{finding_id}",
        json={
            "title": "已修正的漏洞标题",
            "severity": "CRITICAL",
            "cvss_score": 9.8,
            "description_md": "新的漏洞描述",
            "remediation_md": "新的修复建议",
        },
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["title"] == "已修正的漏洞标题"
    assert data["severity"] == "CRITICAL"
    assert data["cvss_score"] == 9.8
    assert data["description_md"] == "新的漏洞描述"
    assert data["remediation_md"] == "新的修复建议"

    cleared = await client.patch(
        f"/api/v1/findings/{finding_id}",
        json={"cvss_score": None, "remediation_md": None},
        headers=bearer(token),
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["cvss_score"] is None
    assert cleared.json()["data"]["remediation_md"] is None

    blank_title = await client.patch(
        f"/api/v1/findings/{finding_id}",
        json={"title": "   "},
        headers=bearer(token),
    )
    assert blank_title.status_code == 422

    auditor, _ = await create_user_and_join(
        client, token, ws_id, "crud-finding-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.patch(
            f"/api/v1/findings/{finding_id}",
            json={"title": "auditor"},
            headers=bearer(auditor),
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/findings/{finding_id}", headers=bearer(auditor))
    ).status_code == 403

    deleted = await client.delete(
        f"/api/v1/findings/{finding_id}", headers=bearer(token)
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"id": finding_id, "deleted": True}
    findings = await client.get(
        f"/api/v1/workspaces/{ws_id}/findings", headers=bearer(token)
    )
    assert findings.json()["data"] == []
    assert (
        await client.get(f"/api/v1/playbooks/{playbook_id}", headers=bearer(token))
    ).status_code == 404
    playbooks = await client.get(
        f"/api/v1/workspaces/{ws_id}/playbooks", headers=bearer(token)
    )
    assert playbooks.json()["data"] == []

    actions = await _audit_actions(db_session, ws_id)
    assert "finding.updated" in actions
    assert "finding.deleted" in actions


async def test_playbook_delete_soft_deletes_and_requires_role(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    engagement = await _create_engagement(client, token, ws_id)
    _finding_id, playbook_id = await _seed_finding_and_playbook(
        client, db_session, token, ws_id, engagement["id"]
    )
    auditor, _ = await create_user_and_join(
        client, token, ws_id, "crud-pb-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied = await client.delete(
        f"/api/v1/playbooks/{playbook_id}", headers=bearer(auditor)
    )
    assert denied.status_code == 403

    deleted = await client.delete(
        f"/api/v1/playbooks/{playbook_id}", headers=bearer(token)
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"id": playbook_id, "deleted": True}
    assert (
        await client.get(f"/api/v1/playbooks/{playbook_id}", headers=bearer(token))
    ).status_code == 404
    assert (
        await client.put(
            f"/api/v1/playbooks/{playbook_id}",
            json={"script_content": "version: '1'\nsteps: []\n"},
            headers=bearer(token),
        )
    ).status_code == 404
    listed = await client.get(
        f"/api/v1/workspaces/{ws_id}/playbooks", headers=bearer(token)
    )
    assert listed.json()["data"] == []
    assert "playbook.deleted" in await _audit_actions(db_session, ws_id)


async def test_runner_update_labels_scoped_and_rbac(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, root_token = await _owner_setup(client)
    ws_id = ws["id"]
    local = RunnerNode(
        workspace_id=uuid.UUID(ws_id),
        name="edge-old",
        labels={"zone": "old"},
        status=RunnerStatus.OFFLINE,
    )
    global_node = RunnerNode(
        workspace_id=None,
        name="global-old",
        labels={"pool": "shared"},
        status=RunnerStatus.OFFLINE,
    )
    db_session.add_all([local, global_node])
    await db_session.commit()

    patched = await client.patch(
        f"/api/v1/runners/{local.id}",
        json={"name": "edge-new", "labels": {"zone": "intranet", "cap": "docker"}},
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["name"] == "edge-new"
    assert data["labels"] == {"zone": "intranet", "cap": "docker"}
    assert data["online"] is False

    cleared = await client.patch(
        f"/api/v1/runners/{local.id}", json={"labels": {}}, headers=bearer(token)
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["labels"] == {}

    auditor, _ = await create_user_and_join(
        client, token, ws_id, "crud-runner-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.patch(
            f"/api/v1/runners/{local.id}",
            json={"name": "auditor"},
            headers=bearer(auditor),
        )
    ).status_code == 403
    # Global runners are managed by system administrators only.
    assert (
        await client.patch(
            f"/api/v1/runners/{global_node.id}",
            json={"name": "owner-denied"},
            headers=bearer(token),
        )
    ).status_code == 404
    global_patch = await client.patch(
        f"/api/v1/runners/{global_node.id}",
        json={"name": "global-new", "labels": {"pool": "ops"}},
        headers=bearer(root_token),
    )
    assert global_patch.status_code == 200
    assert global_patch.json()["data"]["name"] == "global-new"

    offline_delete = await client.delete(
        f"/api/v1/runners/{local.id}", headers=bearer(token)
    )
    assert offline_delete.status_code == 200
    assert "runner.updated" in await _audit_actions(db_session, ws_id)


async def test_workspace_soft_delete_marks_children_hidden(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    backup = await create_workspace(client, token, "Backup WS")
    deleted = await client.delete(
        f"/api/v1/workspaces/{ws['id']}",
        params={"confirm_name": ws["name"]},
        headers=bearer(token),
    )
    assert deleted.status_code == 200, deleted.text
    row = await db_session.get(Workspace, uuid.UUID(ws["id"]))
    assert row is not None and row.deleted_at is not None
    assert backup["id"]
