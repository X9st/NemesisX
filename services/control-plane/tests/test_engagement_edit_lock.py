"""Execution-config lock tests for PATCH /api/v1/engagements/{engagement_id}."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.domain.enums import EngagementStatus
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import Engagement
from tests.helpers import bearer, create_workspace, problem, register


async def _setup_engagement(
    client: AsyncClient,
) -> tuple[str, str, str]:
    token, _ = await register(client, "lock-owner@example.com")
    workspace = await create_workspace(client, token, "Lock WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "测试任务",
            "description": "https://scope.example 授权边界",
            "operation_mode": "READ_ONLY",
            "safety_policy": {"max_steps": 10, "max_tokens": 2000, "note": "旧备注"},
            "runner_selector": {"zone": "intranet"},
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], str(response.json()["data"]["id"])


async def test_engagement_non_draft_only_name_editable(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id, eid = await _setup_engagement(client)
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.RUNNING
    await db_session.commit()

    locked_message = "任务已启动，执行配置已锁定，仅支持修改任务名称"
    attempts: list[tuple[dict[str, Any], str]] = [
        ({"description": "https://other.example"}, "description"),
        ({"safety_policy": {"max_steps": 30}}, "safety_policy"),
        ({"runner_selector": {"zone": "dmz"}}, "runner_selector"),
        (
            {"name": "连带改名的越权配置", "description": "https://other.example"},
            "description",
        ),
    ]
    for payload, field in attempts:
        denied = await client.patch(
            f"/api/v1/engagements/{eid}", json=payload, headers=bearer(token)
        )
        assert denied.status_code == 409
        body = problem(denied)
        assert body["code"] == "conflict"
        assert body["detail"] == locked_message
        assert body["locked_fields"] == [field]

    unchanged = await client.get(f"/api/v1/engagements/{eid}", headers=bearer(token))
    data = unchanged.json()["data"]
    assert data["name"] == "测试任务"
    assert data["description"] == "https://scope.example 授权边界"
    assert data["runner_selector"] == {"zone": "intranet"}
    assert data["safety_policy"] == {
        "max_steps": 10,
        "max_tokens": 2000,
        "note": "旧备注",
    }

    renamed = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={"name": "运行中仅改名"},
        headers=bearer(token),
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["data"]["name"] == "运行中仅改名"

    # Re-sending unchanged locked values alongside a rename is not a lock violation.
    same = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={
            "name": "运行中再次改名",
            "description": "https://scope.example 授权边界",
            "safety_policy": {"max_steps": 10, "max_tokens": 2000, "note": "旧备注"},
            "runner_selector": {"zone": "intranet"},
        },
        headers=bearer(token),
    )
    assert same.status_code == 200, same.text

    # The workbench security-mode switch remains available after start.
    switched = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={"operation_mode": "ACTIVE_VERIFY"},
        headers=bearer(token),
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["data"]["operation_mode"] == "ACTIVE_VERIFY"

    audit_rows = (
        (
            await db_session.execute(
                select(AuditLog)
                .where(
                    AuditLog.workspace_id == uuid.UUID(ws_id),
                    AuditLog.action == "engagement.updated",
                    AuditLog.resource_id == eid,
                )
                .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            )
        )
        .scalars()
        .all()
    )
    assert [row.after_snapshot["name"] for row in audit_rows] == [
        "运行中仅改名",
        "运行中再次改名",
        "运行中再次改名",
    ]
    assert audit_rows[0].before_snapshot["name"] == "测试任务"

    # Terminal statuses stay locked too.
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.COMPLETED
    await db_session.commit()
    completed_denied = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={"safety_policy": {"max_steps": 1}},
        headers=bearer(token),
    )
    assert completed_denied.status_code == 409
    completed_rename = await client.patch(
        f"/api/v1/engagements/{eid}",
        json={"name": "完成后改名"},
        headers=bearer(token),
    )
    assert completed_rename.status_code == 200
