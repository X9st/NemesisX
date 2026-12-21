"""Archive / unarchive engagement control actions and status restoration."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient

from app.domain.enums import EngagementStatus
from app.domain.models.engagement import Engagement
from tests.helpers import bearer, create_workspace, problem, register


async def _setup(client: AsyncClient) -> tuple[str, str]:
    token, _ = await register(client, "archive-owner@example.com")
    workspace = await create_workspace(client, token, "Archive WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={"name": "归档测试任务", "operation_mode": "READ_ONLY"},
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, str(response.json()["data"]["id"])


async def test_archive_restores_previous_status_and_blocks_archived_resume(
    client: AsyncClient, db_session: Any
) -> None:
    token, eid = await _setup(client)
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.CANCELLED
    engagement.terminal_reason = "USER_CANCELLED"
    await db_session.commit()

    archived = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "archive"},
        headers=bearer(token),
    )
    assert archived.status_code == 200, archived.text
    data = archived.json()["data"]
    assert data["status"] == "ARCHIVED"

    await db_session.refresh(engagement)
    assert engagement.archived_from_status == "CANCELLED"

    blocked = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "resume"},
        headers=bearer(token),
    )
    assert blocked.status_code == 409
    assert "ARCHIVED" in problem(blocked)["detail"]

    restored = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "unarchive"},
        headers=bearer(token),
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["data"]["status"] == "CANCELLED"
    await db_session.refresh(engagement)
    assert engagement.archived_from_status is None

    not_archived = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "unarchive"},
        headers=bearer(token),
    )
    assert not_archived.status_code == 409
    assert "尚未归档" in problem(not_archived)["detail"]


async def test_archive_rejects_active_engagement_and_is_idempotent(
    client: AsyncClient, db_session: Any
) -> None:
    token, eid = await _setup(client)
    engagement = await db_session.get(Engagement, uuid.UUID(eid))
    assert engagement is not None
    engagement.status = EngagementStatus.RUNNING
    await db_session.commit()

    denied = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "archive"},
        headers=bearer(token),
    )
    assert denied.status_code == 409
    assert "归档" in problem(denied)["detail"]

    engagement.status = EngagementStatus.DRAFT
    await db_session.commit()
    first = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "archive"},
        headers=bearer(token),
    )
    assert first.status_code == 200 and first.json()["data"]["status"] == "ARCHIVED"
    second = await client.post(
        f"/api/v1/engagements/{eid}/control",
        json={"action": "archive"},
        headers=bearer(token),
    )
    assert second.status_code == 200 and second.json()["data"]["status"] == "ARCHIVED"

    listed = await client.get(
        f"/api/v1/workspaces/{engagement.workspace_id}/engagements",
        headers=bearer(token),
    )
    assert listed.status_code == 200
    statuses = {item["id"]: item["status"] for item in listed.json()["data"]}
    assert statuses[eid] == "ARCHIVED"
