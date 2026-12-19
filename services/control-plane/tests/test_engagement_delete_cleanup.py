"""Selective cleanup options for DELETE /api/v1/engagements/{engagement_id}."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select

from app.domain.enums import FindingStatus, LlmInvocationRole, LlmInvocationStatus, Severity
from app.domain.models.asset import Asset
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import Engagement
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook
from app.domain.models.infra import LlmInvocationLog
from tests.helpers import bearer, create_asset, create_workspace, register


async def _create_engagement(
    client: AsyncClient, token: str, ws_id: str, name: str
) -> str:
    response = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={"name": name, "operation_mode": "READ_ONLY"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


async def _setup(
    client: AsyncClient, db_session: Any, email: str
) -> dict[str, Any]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, f"Cleanup {email}")
    ws_id = str(workspace["id"])
    target_id = await _create_engagement(client, token, ws_id, "Delete Target")
    other_id = await _create_engagement(client, token, ws_id, "Other Task")

    exclusive_resp = await create_asset(
        client, token, ws_id, asset_type="WEB_APP", identifier="https://exclusive.example"
    )
    shared_resp = await create_asset(
        client, token, ws_id, asset_type="WEB_APP", identifier="https://shared.example"
    )
    assert exclusive_resp.status_code == 201, exclusive_resp.text
    assert shared_resp.status_code == 201, shared_resp.text
    exclusive_id = uuid.UUID(exclusive_resp.json()["data"]["id"])
    shared_id = uuid.UUID(shared_resp.json()["data"]["id"])

    target_finding = Finding(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=uuid.UUID(target_id),
        asset_id=exclusive_id,
        fingerprint="a" * 64,
        title="目标任务独占漏洞",
        vuln_class="SQLI",
        severity=Severity.HIGH,
        status=FindingStatus.CONFIRMED,
        description_md="desc",
    )
    shared_target_finding = Finding(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=uuid.UUID(target_id),
        asset_id=shared_id,
        fingerprint="b" * 64,
        title="目标任务共享资产漏洞",
        vuln_class="IDOR",
        severity=Severity.MEDIUM,
        status=FindingStatus.TRIAGING,
    )
    other_finding = Finding(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=uuid.UUID(other_id),
        asset_id=shared_id,
        fingerprint="c" * 64,
        title="其他任务引用共享资产",
        vuln_class="XSS",
        severity=Severity.LOW,
        status=FindingStatus.CONFIRMED,
    )
    db_session.add_all([target_finding, shared_target_finding, other_finding])
    await db_session.flush()

    playbook = Playbook(
        workspace_id=uuid.UUID(ws_id),
        finding_id=target_finding.id,
        format="NEMESIS_YAML",
        script_content="version: '1'\nsteps: []\n",
        version=1,
        is_verified=True,
    )
    target_capsule = EvidenceCapsule(
        finding_id=target_finding.id,
        capsule_type="HTTP_TRAFFIC",
        s3_object_key="runner://target-1",
        sha256_checksum="e" * 64,
        summary_meta={},
    )
    shared_target_capsule = EvidenceCapsule(
        finding_id=shared_target_finding.id,
        capsule_type="HTTP_TRAFFIC",
        s3_object_key="runner://target-2",
        sha256_checksum="d" * 64,
        summary_meta={},
    )
    other_capsule = EvidenceCapsule(
        finding_id=other_finding.id,
        capsule_type="HTTP_TRAFFIC",
        s3_object_key="runner://other-1",
        sha256_checksum="f" * 64,
        summary_meta={},
    )
    target_log = LlmInvocationLog(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=uuid.UUID(target_id),
        role=LlmInvocationRole.STRATEGIST,
        status=LlmInvocationStatus.SUCCESS,
        prompt_tokens=10,
        completion_tokens=5,
        redacted_summary={},
    )
    other_log = LlmInvocationLog(
        workspace_id=uuid.UUID(ws_id),
        engagement_id=uuid.UUID(other_id),
        role=LlmInvocationRole.OPERATOR,
        status=LlmInvocationStatus.SUCCESS,
        redacted_summary={},
    )
    db_session.add_all(
        [playbook, target_capsule, shared_target_capsule, other_capsule, target_log, other_log]
    )
    await db_session.commit()
    return {
        "token": token,
        "ws_id": ws_id,
        "target_id": target_id,
        "other_id": other_id,
        "exclusive_id": exclusive_id,
        "shared_id": shared_id,
        "target_finding_id": target_finding.id,
        "shared_target_finding_id": shared_target_finding.id,
        "other_finding_id": other_finding.id,
        "playbook_id": playbook.id,
        "target_capsule_id": target_capsule.id,
        "other_capsule_id": other_capsule.id,
        "target_log_id": target_log.id,
        "other_log_id": other_log.id,
    }


async def _audit_after(db_session: Any, engagement_id: str) -> dict[str, Any]:
    row = await db_session.scalar(
        select(AuditLog)
        .where(
            AuditLog.action == "engagement.deleted",
            AuditLog.resource_id == engagement_id,
        )
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(1)
    )
    assert row is not None and row.after_snapshot is not None
    return dict(row.after_snapshot)


async def _count(session: Any, model: Any, *where: Any) -> int:
    stmt = select(func.count()).select_from(model)
    for clause in where:
        stmt = stmt.where(clause)
    return int((await session.scalar(stmt)) or 0)


async def test_default_delete_keeps_related_data(
    client: AsyncClient, db_session: Any
) -> None:
    ctx = await _setup(client, db_session, "cleanup-default@example.com")
    response = await client.delete(
        f"/api/v1/engagements/{ctx['target_id']}", headers=bearer(ctx["token"])
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"id": ctx["target_id"], "deleted": True}

    db_session.expire_all()
    engagement = await db_session.get(Engagement, uuid.UUID(ctx["target_id"]))
    assert engagement is not None and engagement.deleted_at is not None
    target_finding = await db_session.get(Finding, ctx["target_finding_id"])
    assert target_finding is not None and target_finding.deleted_at is None
    playbook = await db_session.get(Playbook, ctx["playbook_id"])
    assert playbook is not None and playbook.deleted_at is None
    asset = await db_session.get(Asset, ctx["exclusive_id"])
    assert asset is not None and asset.deleted_at is None
    capsule = await db_session.get(EvidenceCapsule, ctx["target_capsule_id"])
    assert capsule is not None
    log = await db_session.get(LlmInvocationLog, ctx["target_log_id"])
    assert log is not None

    after = await _audit_after(db_session, ctx["target_id"])
    for flag in (
        "delete_assets",
        "delete_findings",
        "delete_playbooks",
        "delete_evidence",
        "delete_llm_logs",
    ):
        assert after[flag] is False
    assert after["deleted_findings"] == 0
    assert after["deleted_assets"] == 0


async def test_full_cleanup_and_shared_asset_retention(
    client: AsyncClient, db_session: Any
) -> None:
    ctx = await _setup(client, db_session, "cleanup-full@example.com")
    response = await client.request(
        "DELETE",
        f"/api/v1/engagements/{ctx['target_id']}",
        json={
            "delete_assets": True,
            "delete_findings": True,
            "delete_playbooks": True,
            "delete_evidence": True,
            "delete_llm_logs": True,
        },
        headers=bearer(ctx["token"]),
    )
    assert response.status_code == 200, response.text

    db_session.expire_all()
    for finding_id in (ctx["target_finding_id"], ctx["shared_target_finding_id"]):
        finding = await db_session.get(Finding, finding_id)
        assert finding is not None and finding.deleted_at is not None
    other_finding = await db_session.get(Finding, ctx["other_finding_id"])
    assert other_finding is not None and other_finding.deleted_at is None

    playbook = await db_session.get(Playbook, ctx["playbook_id"])
    assert playbook is not None and playbook.deleted_at is not None
    exclusive_asset = await db_session.get(Asset, ctx["exclusive_id"])
    assert exclusive_asset is not None and exclusive_asset.deleted_at is not None
    shared_asset = await db_session.get(Asset, ctx["shared_id"])
    assert shared_asset is not None and shared_asset.deleted_at is None

    assert await _count(
        db_session,
        EvidenceCapsule,
        EvidenceCapsule.finding_id.in_(
            [ctx["target_finding_id"], ctx["shared_target_finding_id"]]
        ),
    ) == 0
    other_capsule = await db_session.get(EvidenceCapsule, ctx["other_capsule_id"])
    assert other_capsule is not None
    assert await _count(
        db_session,
        LlmInvocationLog,
        LlmInvocationLog.engagement_id == uuid.UUID(ctx["target_id"]),
    ) == 0
    other_log = await db_session.get(LlmInvocationLog, ctx["other_log_id"])
    assert other_log is not None

    after = await _audit_after(db_session, ctx["target_id"])
    assert after["delete_assets"] is True
    assert after["delete_findings"] is True
    assert after["delete_playbooks"] is True
    assert after["delete_evidence"] is True
    assert after["delete_llm_logs"] is True
    assert after["deleted_findings"] == 2
    assert after["deleted_playbooks"] == 1
    assert after["deleted_assets"] == 1
    assert after["shared_assets_retained"] == 1
    assert after["deleted_evidence"] == 2
    assert after["deleted_llm_logs"] == 1


async def test_selective_findings_cleanup_only(
    client: AsyncClient, db_session: Any
) -> None:
    ctx = await _setup(client, db_session, "cleanup-partial@example.com")
    response = await client.request(
        "DELETE",
        f"/api/v1/engagements/{ctx['target_id']}",
        json={"delete_findings": True},
        headers=bearer(ctx["token"]),
    )
    assert response.status_code == 200, response.text

    db_session.expire_all()
    finding = await db_session.get(Finding, ctx["target_finding_id"])
    assert finding is not None and finding.deleted_at is not None
    playbook = await db_session.get(Playbook, ctx["playbook_id"])
    assert playbook is not None and playbook.deleted_at is None
    asset = await db_session.get(Asset, ctx["exclusive_id"])
    assert asset is not None and asset.deleted_at is None
    capsule = await db_session.get(EvidenceCapsule, ctx["target_capsule_id"])
    assert capsule is not None
    log = await db_session.get(LlmInvocationLog, ctx["target_log_id"])
    assert log is not None

    after = await _audit_after(db_session, ctx["target_id"])
    assert after["delete_findings"] is True
    assert after["delete_playbooks"] is False
    assert after["deleted_findings"] == 2
    assert after["deleted_playbooks"] == 0
    assert after["deleted_assets"] == 0
    assert after["deleted_evidence"] == 0
    assert after["deleted_llm_logs"] == 0
