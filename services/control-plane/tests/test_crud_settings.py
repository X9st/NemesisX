"""CRUD completeness tests: workspace settings, vault, LLM routing, notifications, audit."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.api import notifications as notifications_api
from app.domain.enums import (
    EngagementStatus,
    NotificationChannelType,
    SecretType,
)
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import Engagement
from app.domain.models.identity import SecretVault
from app.domain.models.infra import NotificationChannel, NotificationRule
from tests.helpers import (
    bearer,
    create_user_and_join,
    create_workspace,
    problem,
    register,
)


async def _owner_setup(
    client: AsyncClient,
    email: str = "settings-owner@example.com",
) -> tuple[str, dict[str, Any], str]:
    root_token, _ = await register(client, "root@example.com")
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Settings CRUD WS")
    return token, workspace, root_token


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


async def test_workspace_delete_guards_confirm_name_and_rbac(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    second = await create_workspace(client, token, "Settings Backup WS")
    url = f"/api/v1/workspaces/{ws_id}"

    missing_confirm = await client.delete(url, headers=bearer(token))
    assert missing_confirm.status_code == 400
    assert problem(missing_confirm)["code"] == "bad_request"
    wrong_confirm = await client.delete(
        url, params={"confirm_name": "Nope"}, headers=bearer(token)
    )
    assert wrong_confirm.status_code == 400

    operator, _ = await create_user_and_join(
        client, token, ws_id, "ws-operator@example.com", "REDTEAM_OPERATOR"
    )
    denied = await client.delete(
        url, params={"confirm_name": ws["name"]}, headers=bearer(operator)
    )
    assert denied.status_code == 403

    engagement = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={"name": "运行中任务"},
        headers=bearer(token),
    )
    assert engagement.status_code == 201
    row = await db_session.get(Engagement, uuid.UUID(engagement.json()["data"]["id"]))
    assert row is not None
    row.status = EngagementStatus.RUNNING
    await db_session.commit()
    active_blocked = await client.delete(
        url, params={"confirm_name": ws["name"]}, headers=bearer(token)
    )
    assert active_blocked.status_code == 409
    assert "进行中的渗透任务" in problem(active_blocked)["detail"]

    # Finished engagements no longer block deletion.
    row.status = EngagementStatus.COMPLETED
    await db_session.commit()

    solo_token, _ = await register(client, "solo-owner@example.com")
    solo = await create_workspace(client, solo_token, "Solo WS")
    sole_blocked = await client.delete(
        f"/api/v1/workspaces/{solo['id']}",
        params={"confirm_name": solo["name"]},
        headers=bearer(solo_token),
    )
    assert sole_blocked.status_code == 409
    assert "至少保留一个工作空间" in problem(sole_blocked)["detail"]

    deleted = await client.delete(
        url, params={"confirm_name": ws["name"]}, headers=bearer(token)
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"id": ws_id, "deleted": True}
    listed = await client.get("/api/v1/workspaces", headers=bearer(token))
    assert [item["id"] for item in listed.json()["data"]] == [second["id"]]
    assert "workspace.deleted" in await _audit_actions(db_session, ws_id)


async def test_secret_update_rotate_and_reference_guarded_delete(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    base = f"/api/v1/workspaces/{ws_id}/secrets"
    created = await client.post(
        base,
        json={
            "name": "旧模型凭证",
            "secret_type": "LLM_KEY",
            "payload": {"api_key": "sk-old-value"},
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    secret_id = created.json()["data"]["id"]

    patched = await client.patch(
        f"{base}/{secret_id}",
        json={"name": "新模型凭证", "payload": {"api_key": "sk-rotated-new"}},
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["name"] == "新模型凭证"
    revealed = await client.post(f"{base}/{secret_id}/reveal", headers=bearer(token))
    assert revealed.json()["data"]["payload"] == {"api_key": "sk-rotated-new"}

    empty_patch = await client.patch(f"{base}/{secret_id}", json={}, headers=bearer(token))
    assert empty_patch.status_code == 422
    auditor, _ = await create_user_and_join(
        client, token, ws_id, "secret-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.patch(
            f"{base}/{secret_id}", json={"name": "denied"}, headers=bearer(auditor)
        )
    ).status_code == 403
    assert (
        await client.delete(f"{base}/{secret_id}", headers=bearer(auditor))
    ).status_code == 403

    endpoint = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints",
        json={
            "name": "引用凭证的端点",
            "provider": "OPENAI_COMPAT",
            "tier": "TIER_1_REASONING",
            "base_url": "https://llm.example.com/v1",
            "model_name": "test-model",
            "secret_vault_id": secret_id,
        },
        headers=bearer(token),
    )
    assert endpoint.status_code == 201, endpoint.text
    endpoint_id = endpoint.json()["data"]["id"]

    blocked_ep = await client.delete(f"{base}/{secret_id}", headers=bearer(token))
    assert blocked_ep.status_code == 409
    detail = problem(blocked_ep)["detail"]
    assert "模型路由端点" in detail and "引用凭证的端点" in detail

    channel_id = uuid.uuid4()
    db_session.add(
        NotificationChannel(
            id=channel_id,
            workspace_id=uuid.UUID(ws_id),
            name="引用凭证的告警群",
            channel_type=NotificationChannelType.FEISHU,
            config_json={"webhook_url": "https://open.feishu.cn/hook"},
            secret_vault_id=uuid.UUID(secret_id),
            is_enabled=True,
        )
    )
    await db_session.commit()
    deleted_ep = await client.delete(
        f"/api/v1/llm-endpoints/{endpoint_id}", headers=bearer(token)
    )
    assert deleted_ep.status_code == 200
    blocked_channel = await client.delete(f"{base}/{secret_id}", headers=bearer(token))
    assert blocked_channel.status_code == 409
    assert "通知渠道" in problem(blocked_channel)["detail"]

    deleted_channel = await client.delete(
        f"/api/v1/notification-channels/{channel_id}", headers=bearer(token)
    )
    assert deleted_channel.status_code == 200
    deleted = await client.delete(f"{base}/{secret_id}", headers=bearer(token))
    assert deleted.status_code == 200, deleted.text
    listed = await client.get(base, headers=bearer(token))
    assert listed.json()["data"] == []

    audits = (
        (
            await db_session.execute(
                select(AuditLog)
                .where(AuditLog.workspace_id == uuid.UUID(ws_id))
                .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            )
        )
        .scalars()
        .all()
    )
    actions = [row.action for row in audits]
    assert "vault.secret.updated" in actions
    assert "vault.secret.deleted" in actions
    updated = next(row for row in audits if row.action == "vault.secret.updated")
    serialized = json.dumps(
        {"before": updated.before_snapshot, "after": updated.after_snapshot},
        ensure_ascii=False,
        default=str,
    )
    assert "sk-rotated-new" not in serialized
    assert updated.after_snapshot is not None
    assert updated.after_snapshot["changed_fields"] == ["name", "payload"]


async def test_llm_endpoint_edit_toggle_rbac_and_delete(client: AsyncClient) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints",
        json={
            "name": "旧端点",
            "provider": "OPENAI_COMPAT",
            "tier": "TIER_2_WORKHORSE",
            "base_url": "https://old.example.com/v1",
            "model_name": "old-model",
            "weight": 100,
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    endpoint_id = created.json()["data"]["id"]

    patched = await client.patch(
        f"/api/v1/llm-endpoints/{endpoint_id}",
        json={
            "name": "新端点",
            "provider": "OPENAI_COMPAT",
            "tier": "TIER_3_FAST",
            "base_url": "https://new.example.com/v1",
            "model_name": "new-model",
            "weight": 55,
            "health_status": "DISABLED",
        },
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["name"] == "新端点"
    assert data["tier"] == "TIER_3_FAST"
    assert data["base_url"] == "https://new.example.com/v1"
    assert data["model_name"] == "new-model"
    assert data["weight"] == 55
    assert data["health_status"] == "DISABLED"

    enabled = await client.patch(
        f"/api/v1/llm-endpoints/{endpoint_id}",
        json={"health_status": "HEALTHY"},
        headers=bearer(token),
    )
    assert enabled.status_code == 200
    assert enabled.json()["data"]["health_status"] == "HEALTHY"

    bad_url = await client.patch(
        f"/api/v1/llm-endpoints/{endpoint_id}",
        json={"base_url": "ftp://bad.example"},
        headers=bearer(token),
    )
    assert bad_url.status_code == 400

    operator, _ = await create_user_and_join(
        client, token, ws_id, "llm-operator@example.com", "REDTEAM_OPERATOR"
    )
    assert (
        await client.patch(
            f"/api/v1/llm-endpoints/{endpoint_id}",
            json={"weight": 10},
            headers=bearer(operator),
        )
    ).status_code == 403

    deleted = await client.delete(
        f"/api/v1/llm-endpoints/{endpoint_id}", headers=bearer(token)
    )
    assert deleted.status_code == 200
    listed = await client.get(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints", headers=bearer(token)
    )
    assert listed.json()["data"] == []


async def test_notification_channel_edit_rules_toggle_delete(
    client: AsyncClient, db_session: Any, monkeypatch: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]

    class _Resolved:
        def __init__(self, url: str) -> None:
            self.url = url

    async def _validate(url: str, **_kwargs: Any) -> Any:
        return _Resolved(url)

    monkeypatch.setattr(notifications_api, "resolve_and_validate_url", _validate)
    base = f"/api/v1/workspaces/{ws_id}/notification-channels"
    created = await client.post(
        base,
        json={
            "name": "旧告警群",
            "channel_type": "FEISHU",
            "config_json": {"webhook_url": "https://open.feishu.cn/hook/old"},
            "rules": [
                {"event_types": ["finding.discovered"], "min_severity": "HIGH"}
            ],
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    channel_id = created.json()["data"]["id"]
    assert created.json()["data"]["rules"] == [
        {"event_types": ["finding.discovered"], "min_severity": "HIGH"}
    ]

    patched = await client.patch(
        f"/api/v1/notification-channels/{channel_id}",
        json={
            "name": "新告警群",
            "config_json": {"webhook_url": "https://open.feishu.cn/hook/new"},
            "is_enabled": False,
            "rules": [
                {
                    "event_types": ["finding.confirmed", "gateway.alert"],
                    "min_severity": "MEDIUM",
                }
            ],
        },
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["name"] == "新告警群"
    assert data["is_enabled"] is False
    assert data["config_json"]["webhook_url"].endswith("/hook/new")
    assert data["rules"] == [
        {
            "event_types": ["finding.confirmed", "gateway.alert"],
            "min_severity": "MEDIUM",
        }
    ]
    rules = (
        (
            await db_session.execute(
                select(NotificationRule).where(
                    NotificationRule.channel_id == uuid.UUID(channel_id)
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rules) == 1
    assert list(rules[0].event_types) == ["finding.confirmed", "gateway.alert"]

    invalid = await client.patch(
        f"/api/v1/notification-channels/{channel_id}",
        json={"rules": [{"event_types": ["does.not.exist"]}]},
        headers=bearer(token),
    )
    assert invalid.status_code == 400

    operator, _ = await create_user_and_join(
        client, token, ws_id, "channel-operator@example.com", "REDTEAM_OPERATOR"
    )
    assert (
        await client.patch(
            f"/api/v1/notification-channels/{channel_id}",
            json={"is_enabled": True},
            headers=bearer(operator),
        )
    ).status_code == 403
    assert (
        await client.delete(
            f"/api/v1/notification-channels/{channel_id}", headers=bearer(operator)
        )
    ).status_code == 403

    deleted = await client.delete(
        f"/api/v1/notification-channels/{channel_id}", headers=bearer(token)
    )
    assert deleted.status_code == 200
    listed = await client.get(base, headers=bearer(token))
    assert listed.json()["data"] == []
    assert "notification_channel.updated" in await _audit_actions(db_session, ws_id)
    assert "notification_channel.deleted" in await _audit_actions(db_session, ws_id)


async def test_audit_logs_are_strictly_read_only(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    base = f"/api/v1/workspaces/{ws_id}/audit-logs"
    listed = await client.get(base, headers=bearer(token))
    assert listed.status_code == 200
    before_count = len(listed.json()["data"])

    for method in ("POST", "PUT", "PATCH", "DELETE"):
        response = await client.request(
            method, base, json={"action": "tampered"}, headers=bearer(token)
        )
        assert response.status_code == 405, (method, response.text)
        item_response = await client.request(
            method,
            f"{base}/{uuid.uuid4()}",
            json={"action": "tampered"},
            headers=bearer(token),
        )
        assert item_response.status_code in {404, 405}

    result = await db_session.execute(
        select(AuditLog).where(AuditLog.workspace_id == uuid.UUID(ws_id))
    )
    rows = result.scalars().all()
    assert all(row.action != "tampered" for row in rows)
    assert len(rows) >= before_count


async def test_secret_model_reference_helpers(client: AsyncClient, db_session: Any) -> None:
    """Reference guard also blocks deletion while only a channel references it."""
    token, ws, _ = await _owner_setup(client)
    ws_id = ws["id"]
    secret = await client.post(
        f"/api/v1/workspaces/{ws_id}/secrets",
        json={
            "name": "仅渠道引用",
            "secret_type": "WEBHOOK_SECRET",
            "payload": {"secret": "channel-signing-secret"},
        },
        headers=bearer(token),
    )
    secret_id = secret.json()["data"]["id"]
    db_session.add(
        NotificationChannel(
            id=uuid.uuid4(),
            workspace_id=uuid.UUID(ws_id),
            name="只引用凭证的渠道",
            channel_type=NotificationChannelType.WEBHOOK,
            config_json={"url": "https://hooks.example.com/hook"},
            secret_vault_id=uuid.UUID(secret_id),
            is_enabled=True,
        )
    )
    await db_session.commit()
    blocked = await client.delete(
        f"/api/v1/workspaces/{ws_id}/secrets/{secret_id}", headers=bearer(token)
    )
    assert blocked.status_code == 409
    assert "通知渠道" in problem(blocked)["detail"]
    row = await db_session.get(SecretVault, uuid.UUID(secret_id))
    assert row is not None and row.deleted_at is None
    assert row.secret_type is SecretType.WEBHOOK_SECRET
    assert row.created_at <= datetime.now(UTC)
