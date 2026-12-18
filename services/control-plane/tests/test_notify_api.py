"""API tests for notification channel management and test delivery."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api import notifications as notifications_api
from app.core.config import Settings
from app.domain.enums import NotificationChannelType
from app.domain.models.audit import AuditLog
from app.domain.models.identity import SecretVault
from app.domain.models.infra import NotificationChannel, NotificationRule
from app.main import create_app
from app.notify import DeliveryResult
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_user_and_join, create_workspace, register


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    engine = make_test_engine(ScriptedRouter(), FakeGateway())
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine)


async def _setup(client: AsyncClient) -> tuple[str, str]:
    token, _ = await register(client, "notify-owner@example.com")
    workspace = await create_workspace(client, token, "Notify WS")
    return token, workspace["id"]


def _fake_validator(monkeypatch: Any) -> list[str]:
    seen: list[str] = []

    class _Resolved:
        def __init__(self, url: str) -> None:
            self.url = url

    async def _validate(url: str, **_kwargs: Any) -> Any:
        seen.append(url)
        return _Resolved(url)

    monkeypatch.setattr(notifications_api, "resolve_and_validate_url", _validate)
    return seen


async def test_channel_create_validation_ssrf_and_secret_masking(
    api: SimpleNamespace, db_session: Any, monkeypatch: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id = await _setup(client)
    base = f"/api/v1/workspaces/{ws_id}/notification-channels"

    # Loopback / private / metadata / userinfo webhook URLs are rejected by SSRF.
    for bad_url in (
        "http://127.0.0.1:8080/hook",
        "http://localhost/hook",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/hook",
        "https://user:pass@hooks.example.com/hook",
        "file:///etc/passwd",
    ):
        rejected = await client.post(
            base,
            json={
                "name": "Bad hook",
                "channel_type": "WEBHOOK",
                "config_json": {"url": bad_url},
            },
            headers=bearer(token),
        )
        assert rejected.status_code == 400, (bad_url, rejected.text)
        assert rejected.json()["code"] == "bad_request"

    missing_url = await client.post(
        base,
        json={"name": "No URL", "channel_type": "SLACK", "config_json": {}},
        headers=bearer(token),
    )
    assert missing_url.status_code == 400

    bad_email = await client.post(
        base,
        json={
            "name": "Bad email",
            "channel_type": "EMAIL",
            "config_json": {"host": "smtp.example.com", "port": 9999},
        },
        headers=bearer(token),
    )
    assert bad_email.status_code == 400

    unknown_event = await client.post(
        base,
        json={
            "name": "Unknown rule",
            "channel_type": "EMAIL",
            "config_json": {
                "host": "smtp.example.com",
                "port": 587,
                "from_addr": "bot@example.com",
                "to_addrs": ["sec@example.com"],
            },
            "rules": [{"event_types": ["unknown.event"]}],
        },
        headers=bearer(token),
    )
    assert unknown_event.status_code == 400

    seen = _fake_validator(monkeypatch)
    created = await client.post(
        base,
        json={
            "name": "Feishu SOC",
            "channel_type": "FEISHU",
            "config_json": {
                "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/abc",
                "secret": "feishu-signing-secret",
            },
            "rules": [
                {"event_types": ["finding.discovered"], "min_severity": "HIGH"},
                {"event_types": [], "min_severity": None},
            ],
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    assert seen == ["https://open.feishu.cn/open-apis/bot/v2/hook/abc"]
    data = created.json()["data"]
    assert data["name"] == "Feishu SOC"
    assert data["channel_type"] == "FEISHU"
    assert data["is_enabled"] is True
    # Signing secrets never leave the API in listings/responses.
    assert "secret" not in data["config_json"]
    assert data["config_json"]["webhook_url"].startswith("https://open.feishu.cn/")
    channel_id = data["id"]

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
    assert len(rules) == 2

    listed = await client.get(base, headers=bearer(token))
    assert listed.status_code == 200
    assert len(listed.json()["data"]) == 1
    assert "secret" not in listed.json()["data"][0]["config_json"]

    # Auditor / operator cannot mutate channels; auditor can read.
    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "notify-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.get(base, headers=bearer(auditor_token))
    ).status_code == 200
    denied = await client.post(
        base,
        json={
            "name": "Denied",
            "channel_type": "EMAIL",
            "config_json": {
                "host": "smtp.example.com",
                "port": 587,
                "from_addr": "bot@example.com",
                "to_addrs": ["sec@example.com"],
            },
        },
        headers=bearer(auditor_token),
    )
    assert denied.status_code == 403

    patched = await client.patch(
        f"/api/v1/notification-channels/{channel_id}",
        json={"is_enabled": False, "name": "Feishu SOC (disabled)"},
        headers=bearer(token),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["is_enabled"] is False
    assert patched.json()["data"]["name"] == "Feishu SOC (disabled)"

    deleted = await client.delete(
        f"/api/v1/notification-channels/{channel_id}", headers=bearer(token)
    )
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted"] is True
    after = await client.get(base, headers=bearer(token))
    assert after.json()["data"] == []
    row = await db_session.scalar(
        select(NotificationChannel).where(NotificationChannel.id == uuid.UUID(channel_id))
    )
    assert row is not None and row.deleted_at is not None


async def test_channel_test_delivery_redacts_and_reports_result(
    api: SimpleNamespace, db_session: Any, monkeypatch: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id = await _setup(client)
    _fake_validator(monkeypatch)
    base = f"/api/v1/workspaces/{ws_id}/notification-channels"

    captured: list[dict[str, Any]] = []

    class FakeDispatcher:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def send(
            self,
            *,
            channel_type: NotificationChannelType,
            config: dict[str, Any],
            text: str,
            payload: dict[str, Any] | None = None,
            secrets: tuple[str, ...] | list[str] = (),
        ) -> DeliveryResult:
            captured.append(
                {
                    "channel_type": channel_type,
                    "config": dict(config),
                    "text": text,
                    "payload": payload,
                    "secrets": list(secrets),
                }
            )
            return DeliveryResult(ok=True, provider=channel_type.value.lower(), status_code=200)

    monkeypatch.setattr(notifications_api, "NotificationDispatcher", FakeDispatcher)

    created = await client.post(
        base,
        json={
            "name": "Ops webhook",
            "channel_type": "DINGTALK",
            "config_json": {
                "webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=abc123",
                "secret": "ding-signing-secret",
            },
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    channel_id = created.json()["data"]["id"]

    tested = await client.post(
        f"/api/v1/notification-channels/{channel_id}/test",
        json={"title": "测试标题", "body": "来自己确认的测试消息"},
        headers=bearer(token),
    )
    assert tested.status_code == 200, tested.text
    data = tested.json()["data"]
    assert data["ok"] is True
    assert data["results"] == [
        {"ok": True, "provider": "dingtalk", "status_code": 200, "error": None}
    ]
    call = captured[0]
    assert call["channel_type"] is NotificationChannelType.DINGTALK
    assert "测试标题" in call["text"]
    assert "来自己确认的测试消息" in call["text"]
    assert "ding-signing-secret" in call["secrets"]
    assert call["payload"]["event_type"] == "notification.test"

    failure: list[str] = []

    class FailingDispatcher(FakeDispatcher):
        async def send(self, **kwargs: Any) -> DeliveryResult:
            failure.append("called")
            return DeliveryResult(ok=False, provider="dingtalk", status_code=503, error="HTTP 503")

    monkeypatch.setattr(notifications_api, "NotificationDispatcher", FailingDispatcher)
    failed = await client.post(
        f"/api/v1/notification-channels/{channel_id}/test", json={}, headers=bearer(token)
    )
    assert failed.status_code == 200
    assert failed.json()["data"]["ok"] is False
    assert failed.json()["data"]["results"][0]["error"] == "HTTP 503"
    assert failure == ["called"]

    audits = (
        (
            await db_session.execute(
                select(AuditLog)
                .where(AuditLog.action == "notification_channel.tested")
                .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            )
        )
        .scalars()
        .all()
    )
    assert [row.after_snapshot for row in audits] == [
        {"ok": True, "provider": "dingtalk"},
        {"ok": False, "provider": "dingtalk"},
    ]


async def test_channel_vault_secret_is_used_for_redaction(
    api: SimpleNamespace, db_session: Any, monkeypatch: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id = await _setup(client)
    _fake_validator(monkeypatch)
    secret = await client.post(
        f"/api/v1/workspaces/{ws_id}/secrets",
        json={
            "name": "webhook-signing",
            "secret_type": "WEBHOOK_SECRET",
            "payload": {"secret": "vault-only-signing-value"},
        },
        headers=bearer(token),
    )
    assert secret.status_code == 201, secret.text
    secret_id = secret.json()["data"]["id"]
    stored = await db_session.get(SecretVault, uuid.UUID(secret_id))
    assert stored is not None and "vault-only-signing-value" not in stored.encrypted_payload

    captured: list[dict[str, Any]] = []

    class FakeDispatcher:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def send(self, **kwargs: Any) -> DeliveryResult:
            captured.append(kwargs)
            return DeliveryResult(ok=True, provider="dingtalk", status_code=200)

    monkeypatch.setattr(notifications_api, "NotificationDispatcher", FakeDispatcher)
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/notification-channels",
        json={
            "name": "Vault signed",
            "channel_type": "DINGTALK",
            "config_json": {"webhook_url": "https://oapi.dingtalk.com/robot/send"},
            "secret_vault_id": secret_id,
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    channel_id = created.json()["data"]["id"]
    tested = await client.post(
        f"/api/v1/notification-channels/{channel_id}/test",
        json={"title": "t", "body": "b"},
        headers=bearer(token),
    )
    assert tested.status_code == 200, tested.text
    assert "vault-only-signing-value" in captured[0]["secrets"]
    assert captured[0]["config"]["secret"] == "vault-only-signing-value"
    # Response never echoes the decrypted secret.
    assert "vault-only-signing-value" not in json.dumps(tested.json())

    bad_secret_ref = await client.post(
        f"/api/v1/workspaces/{ws_id}/notification-channels",
        json={
            "name": "Bad vault ref",
            "channel_type": "EMAIL",
            "config_json": {
                "host": "smtp.example.com",
                "port": 587,
                "from_addr": "bot@example.com",
                "to_addrs": ["sec@example.com"],
            },
            "secret_vault_id": str(uuid.uuid4()),
        },
        headers=bearer(token),
    )
    assert bad_secret_ref.status_code == 400


async def test_channel_auth_and_unknown_error_paths(api: SimpleNamespace) -> None:
    client: AsyncClient = api.client
    token, ws_id = await _setup(client)
    anonymous = await client.get(f"/api/v1/workspaces/{ws_id}/notification-channels")
    assert anonymous.status_code == 401
    outsider_token, _ = await register(client, "notify-outsider@example.com")
    outsider = await client.get(
        f"/api/v1/workspaces/{ws_id}/notification-channels",
        headers=bearer(outsider_token),
    )
    assert outsider.status_code == 404
    missing = await client.post(
        f"/api/v1/notification-channels/{uuid.uuid4()}/test",
        json={},
        headers=bearer(token),
    )
    assert missing.status_code == 404
