"""Workbench attachment upload and command-binding tests."""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.domain.enums import CheckpointNodeType, EngagementStatus
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import (
    CheckpointNode,
    Engagement,
    EngagementAttachment,
)
from app.engine.state import MAX_WORKING_MEMORY_CHARS
from app.events import EVENT_ENGAGEMENT_STATUS
from app.infra.runner_hub import RunnerSessionHub
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_user_and_join, create_workspace, problem, register


@pytest_asyncio.fixture()
async def attachment_engine(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=5)
    engine = make_test_engine(router, FakeGateway(), hub=RunnerSessionHub())
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine, router=router)


async def _setup(
    client: AsyncClient, *, email: str = "att-owner@example.com"
) -> tuple[str, dict[str, Any], str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Attachment WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "附件测试任务", "description": "https://target.example 授权范围"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace, str(response.json()["data"]["id"])


async def _upload(
    client: AsyncClient,
    token: str,
    eid: str,
    *,
    filename: str = "notes.txt",
    content: bytes = "接口 /api/orders 缺少鉴权判断".encode(),
    content_type: str = "text/plain",
) -> Any:
    return await client.post(
        f"/api/v1/engagements/{eid}/attachments",
        files={"file": (filename, content, content_type)},
        headers=bearer(token),
    )


async def _wait_completed(bus: Any, eid: str) -> None:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        statuses = [
            event.data.get("status")
            for event in bus.buffered(eid)
            if event.type == EVENT_ENGAGEMENT_STATUS
        ]
        if "COMPLETED" in statuses:
            return
        await asyncio.sleep(0.05)


async def test_upload_attachment_success_and_audit(
    attachment_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = attachment_engine.client
    token, workspace, eid = await _setup(client)
    content = "POST /api/admin/users 鉴权缺失\n".encode() * 3
    expected_sha = hashlib.sha256(content).hexdigest()

    response = await _upload(
        client, token, eid, filename="../../etc/漏洞说明.txt", content=content
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["meta"]["request_id"]
    data = body["data"]
    assert data["engagement_id"] == eid
    assert data["filename"] == "漏洞说明.txt"
    assert data["content_type"] == "text/plain"
    assert data["size_bytes"] == len(content)
    assert data["sha256"] == expected_sha
    assert data["text_excerpt"] == content.decode().strip()
    assert data["created_at"]

    row = await db_session.get(EngagementAttachment, uuid.UUID(data["id"]))
    assert row is not None
    assert row.object_key == f"attachments/{eid}/{data['id']}.txt"
    settings = attachment_engine.engine.settings
    stored = Path(settings.evidence_local_dir) / row.object_key
    assert stored.read_bytes() == content

    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.workspace_id == uuid.UUID(workspace["id"]),
            AuditLog.action == "engagement.attachment.uploaded",
            AuditLog.resource_id == data["id"],
        )
    )
    assert audit is not None
    assert audit.after_snapshot is not None
    assert audit.after_snapshot == {
        "attachment_id": data["id"],
        "filename": "漏洞说明.txt",
        "size_bytes": len(content),
        "content_type": "text/plain",
        "sha256": expected_sha,
    }

    binary = await _upload(
        client,
        token,
        eid,
        filename="screenshot.PNG",
        content=b"\x89PNG\r\n\x1a\nbinarydata",
        content_type="image/png",
    )
    assert binary.status_code == 201, binary.text
    assert binary.json()["data"]["filename"] == "screenshot.PNG"
    assert binary.json()["data"]["text_excerpt"] is None


async def test_upload_rejects_unsupported_extension(
    attachment_engine: SimpleNamespace,
) -> None:
    client: AsyncClient = attachment_engine.client
    token, _workspace, eid = await _setup(client, email="att-ext@example.com")

    for filename in ("payload.exe", "Makefile", "script.sh"):
        rejected = await _upload(client, token, eid, filename=filename, content=b"data")
        assert rejected.status_code == 400, rejected.text
        body = problem(rejected)
        assert body["code"] == "bad_request"
        assert ".txt" in body["detail"] and ".zip" in body["detail"]


async def test_upload_rejects_empty_file(attachment_engine: SimpleNamespace) -> None:
    client: AsyncClient = attachment_engine.client
    token, _workspace, eid = await _setup(client, email="att-empty@example.com")

    rejected = await _upload(client, token, eid, content=b"")
    assert rejected.status_code == 400, rejected.text
    assert problem(rejected)["code"] == "bad_request"


async def test_upload_rejects_oversized_file_via_engine_settings(
    attachment_engine: SimpleNamespace, monkeypatch: Any
) -> None:
    client: AsyncClient = attachment_engine.client
    token, _workspace, eid = await _setup(client, email="att-size@example.com")
    monkeypatch.setattr(attachment_engine.engine.settings, "attachment_max_bytes", 8)

    rejected = await _upload(client, token, eid, content=b"123456789")
    assert rejected.status_code == 400, rejected.text
    assert problem(rejected)["code"] == "bad_request"

    accepted = await _upload(client, token, eid, content=b"12345678")
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["data"]["size_bytes"] == 8


async def test_upload_rbac_and_archived_guards(
    attachment_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = attachment_engine.client
    token, workspace, eid = await _setup(client, email="att-rbac@example.com")

    auditor, _ = await create_user_and_join(
        client, token, workspace["id"], "att-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied = await _upload(client, auditor, eid, filename="auditor.txt")
    assert denied.status_code == 403
    assert problem(denied)["code"] == "forbidden"

    outsider, _ = await register(client, "att-outsider@example.com")
    await create_workspace(client, outsider, "Outsider WS")
    foreign = await _upload(client, outsider, eid, filename="outsider.txt")
    assert foreign.status_code == 404
    assert problem(foreign)["code"] == "not_found"

    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.ARCHIVED
    await db_session.commit()
    archived = await _upload(client, token, eid, filename="archived.txt")
    assert archived.status_code == 409
    problem_body = problem(archived)
    assert problem_body["code"] == "conflict"
    assert problem_body["detail"] == "任务已归档，无法上传附件"


async def test_draft_intervention_binds_attachment_into_payload_and_memory(
    attachment_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = attachment_engine.client
    bus = attachment_engine.engine.events
    token, workspace, eid = await _setup(client, email="att-bind@example.com")
    excerpt = "订单接口 /api/orders/{id} 使用 id 直接查询，疑似 IDOR"
    uploaded = await _upload(
        client, token, eid, filename="idor-notes.md", content=excerpt.encode()
    )
    assert uploaded.status_code == 201, uploaded.text
    att = uploaded.json()["data"]
    attachment_engine.router.push(
        "STRATEGIST", {"action": "finalize", "summary": "已结合附件完成检查"}
    )

    instruction = "根据附件验证订单接口越权"
    response = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": instruction, "attachment_ids": [att["id"], att["id"]]},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["node_type"] == "HUMAN_INTERVENTION"
    assert data["branch_name"] == "main"
    assert data["payload"]["instruction_override"] == instruction
    bound = data["payload"]["attachments"]
    assert len(bound) == 1
    assert bound[0] == {
        "id": att["id"],
        "filename": "idor-notes.md",
        "content_type": "text/plain",
        "size_bytes": len(excerpt.encode()),
        "sha256": att["sha256"],
        "object_key": f"attachments/{eid}/{att['id']}.md",
        "text_excerpt": excerpt,
    }
    memory = data["state_snapshot"]["working_memory_summary"]
    assert instruction in memory
    assert "[ATTACHMENTS]" in memory
    assert "idor-notes.md" in memory
    assert excerpt in memory
    assert len(memory) <= MAX_WORKING_MEMORY_CHARS

    audit = await db_session.scalar(
        select(AuditLog)
        .where(
            AuditLog.resource_id == eid,
            AuditLog.action == "engagement.intervention.submitted",
        )
        .order_by(AuditLog.created_at.desc())
    )
    assert audit is not None
    assert audit.after_snapshot is not None
    assert audit.after_snapshot["attachment_ids"] == [att["id"]]
    assert audit.after_snapshot["attachment_count"] == 1
    assert audit.after_snapshot["started_from_draft"] is True
    await _wait_completed(bus, eid)


async def test_intervention_rejects_foreign_or_unknown_attachment_ids(
    attachment_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = attachment_engine.client
    token, workspace, eid = await _setup(client, email="att-foreign@example.com")
    other = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "另一个任务"},
        headers=bearer(token),
    )
    assert other.status_code == 201, other.text
    other_eid = str(other.json()["data"]["id"])
    foreign_upload = await _upload(client, token, other_eid, filename="foreign.txt")
    assert foreign_upload.status_code == 201, foreign_upload.text
    foreign_id = foreign_upload.json()["data"]["id"]

    for ids in ([foreign_id], [str(uuid.uuid4())], [foreign_id, str(uuid.uuid4())]):
        rejected = await client.post(
            f"/api/v1/engagements/{eid}/interventions",
            json={"instruction": "不应创建检查点", "attachment_ids": ids},
            headers=bearer(token),
        )
        assert rejected.status_code == 422, rejected.text
        body = problem(rejected)
        assert body["code"] == "unprocessable"
        assert "附件" in body["detail"]

    checkpoints = await db_session.scalar(
        select(func.count())
        .select_from(CheckpointNode)
        .where(CheckpointNode.engagement_id == uuid.UUID(eid))
    )
    assert checkpoints == 0
    audits = await db_session.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(
            AuditLog.resource_id == eid,
            AuditLog.action == "engagement.intervention.submitted",
        )
    )
    assert audits == 0
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    assert engagement.status is EngagementStatus.DRAFT


async def test_intervention_without_attachments_keeps_payload_empty(
    attachment_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = attachment_engine.client
    bus = attachment_engine.engine.events
    token, _workspace, eid = await _setup(client, email="att-none@example.com")
    attachment_engine.router.push(
        "STRATEGIST", {"action": "finalize", "summary": "无附件指令完成"}
    )

    response = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={"instruction": "先做基础侦察"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["payload"]["attachments"] == []
    memory = data["state_snapshot"]["working_memory_summary"]
    assert "先做基础侦察" in memory
    assert "[ATTACHMENTS]" not in memory

    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.resource_id == eid,
            AuditLog.action == "engagement.intervention.submitted",
        )
    )
    assert audit is not None
    assert audit.after_snapshot is not None
    assert audit.after_snapshot["attachment_ids"] == []
    assert audit.after_snapshot["attachment_count"] == 0
    await _wait_completed(bus, eid)


async def test_active_branch_fork_includes_attachment_memory(
    attachment_engine: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = attachment_engine.client
    token, _workspace, eid = await _setup(client, email="att-fork@example.com")
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.PAUSED
    await db_session.commit()
    root = CheckpointNode(
        engagement_id=engagement.id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={"active_goals": ["枚举订单接口"], "working_memory_summary": "root"},
        payload={"root": True},
    )
    db_session.add(root)
    await db_session.commit()

    uploaded = await _upload(
        client, token, eid, filename="cookie.txt", content=b"Cookie: sid=abc123"
    )
    assert uploaded.status_code == 201, uploaded.text
    att = uploaded.json()["data"]
    attachment_engine.router.push(
        "STRATEGIST", {"action": "finalize", "summary": "分支验证完成"}
    )

    response = await client.post(
        f"/api/v1/engagements/{eid}/interventions",
        json={
            "instruction": "使用附件 Cookie 继续验证",
            "branch_name": "main",
            "attachment_ids": [att["id"]],
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["branch_name"].startswith("cmd-")
    assert data["parent_id"] == str(root.id)
    assert len(data["payload"]["attachments"]) == 1
    assert data["payload"]["attachments"][0]["filename"] == "cookie.txt"
    memory = data["state_snapshot"]["working_memory_summary"]
    assert "Cookie: [REDACTED]" in memory
    assert "sid=abc123" not in response.text
    assert "cookie.txt" in memory
    await _wait_completed(attachment_engine.engine.events, eid)
