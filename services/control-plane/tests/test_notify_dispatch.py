"""Tests for NotificationDispatcher workspace event dispatch."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import get_vault_cipher
from app.core.ids import uuid7
from app.domain.enums import NotificationChannelType, SecretType, Severity
from app.domain.models.identity import SecretVault, User, Workspace
from app.domain.models.infra import NotificationChannel, NotificationRule
from app.notify import DeliveryResult, NotificationDispatcher
from tests.test_notify import Capture, fake_resolver

# ------------------------------------------------------------- dispatcher DB


def _channel(
    workspace_id: uuid.UUID,
    name: str,
    channel_type: NotificationChannelType,
    config: dict[str, Any],
    *,
    enabled: bool = True,
    vault_id: uuid.UUID | None = None,
) -> NotificationChannel:
    return NotificationChannel(
        id=uuid7(),
        workspace_id=workspace_id,
        name=name,
        channel_type=channel_type,
        config_json=config,
        secret_vault_id=vault_id,
        is_enabled=enabled,
    )


def _rule(
    workspace_id: uuid.UUID,
    channel: NotificationChannel,
    event_types: list[str],
    min_severity: Severity | None = None,
) -> NotificationRule:
    return NotificationRule(
        id=uuid7(),
        workspace_id=workspace_id,
        channel_id=channel.id,
        event_types=event_types,
        min_severity=min_severity,
        is_enabled=True,
    )


async def test_dispatch_workspace_event_filters_and_redacts_vault_secret(
    db_session: AsyncSession,
) -> None:
    cipher = get_vault_cipher(get_settings().vault_master_key)
    user = User(
        id=uuid7(),
        email=f"notify-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="not-a-real-hash",
        display_name="Notify Tester",
    )
    workspace = Workspace(
        id=uuid7(),
        slug=f"notify-{uuid.uuid4().hex[:8]}",
        name="Notify Workspace",
    )
    db_session.add_all([user, workspace])
    await db_session.flush()

    good_vault = SecretVault(
        id=uuid7(),
        workspace_id=workspace.id,
        name="slack-secret",
        secret_type=SecretType.WEBHOOK_SECRET,
        encrypted_payload=cipher.encrypt(
            json.dumps({"password": "vault-secret-9876"})
        ),
        meta={},
    )
    bad_vault = SecretVault(
        id=uuid7(),
        workspace_id=workspace.id,
        name="broken-secret",
        secret_type=SecretType.WEBHOOK_SECRET,
        encrypted_payload="enc:v1:not-valid-ciphertext",
        meta={},
    )
    db_session.add_all([good_vault, bad_vault])
    await db_session.flush()

    feishu = _channel(
        workspace.id,
        "feishu",
        NotificationChannelType.FEISHU,
        {"webhook_url": "https://feishu.example.com/hook"},
    )
    disabled = _channel(
        workspace.id,
        "disabled",
        NotificationChannelType.SLACK,
        {"webhook_url": "https://slack.example.com/hook"},
        enabled=False,
    )
    other_event = _channel(
        workspace.id,
        "other-event",
        NotificationChannelType.SLACK,
        {"webhook_url": "https://slack.example.com/hook"},
    )
    critical_only = _channel(
        workspace.id,
        "critical-only",
        NotificationChannelType.SLACK,
        {"webhook_url": "https://slack.example.com/hook"},
    )
    slack_vault = _channel(
        workspace.id,
        "slack-vault",
        NotificationChannelType.SLACK,
        {"webhook_url": "https://slack.example.com/hook"},
        vault_id=good_vault.id,
    )
    broken_vault_channel = _channel(
        workspace.id,
        "broken-vault",
        NotificationChannelType.WEBHOOK,
        {"url": "https://webhook.example.com/hook"},
        vault_id=bad_vault.id,
    )
    db_session.add_all(
        [
            feishu,
            disabled,
            other_event,
            critical_only,
            slack_vault,
            broken_vault_channel,
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            _rule(workspace.id, feishu, ["finding.confirmed"], Severity.HIGH),
            _rule(workspace.id, disabled, ["finding.confirmed"], Severity.HIGH),
            _rule(workspace.id, other_event, ["scan.completed"], None),
            _rule(
                workspace.id, critical_only, ["finding.confirmed"], Severity.CRITICAL
            ),
            _rule(workspace.id, slack_vault, [], None),
            _rule(workspace.id, broken_vault_channel, [], None),
        ]
    )
    await db_session.flush()

    capture = Capture()
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    results = await dispatcher.dispatch_workspace_event(
        db_session,
        workspace_id=workspace.id,
        event_type="finding.confirmed",
        severity=Severity.HIGH,
        title="SQL injection confirmed",
        body=(
            "vault leak vault-secret-9876 and token sk-abcdefghijkl "
            "plus Authorization: Bearer abcdef123456"
        ),
        payload={
            "password": "payload-secret-value",
            "note": "Bearer abcdef123456",
        },
    )
    assert all(isinstance(item, DeliveryResult) for item in results)
    by_provider: dict[str, list[DeliveryResult]] = {}
    for item in results:
        by_provider.setdefault(item.provider, []).append(item)
    assert sorted(by_provider) == ["FEISHU", "SLACK", "WEBHOOK"]
    assert by_provider["FEISHU"][0].ok is True
    assert by_provider["SLACK"][0].ok is True
    assert by_provider["WEBHOOK"][0].ok is False
    assert "secret vault unavailable" in (by_provider["WEBHOOK"][0].error or "")

    # Only the two healthy matching channels performed an HTTP request.
    assert len(capture.requests) == 2
    hosts = sorted(request.headers["host"] for request in capture.requests)
    assert hosts == ["feishu.example.com", "slack.example.com"]
    for request in capture.requests:
        raw = request.content.decode("utf-8")
        assert "payload-secret-value" not in raw
        assert "abcdef123456" not in raw
        assert "sk-abcdefghijkl" not in raw
        assert "[REDACTED]" in raw
    slack_requests = [
        request
        for request in capture.requests
        if request.headers["host"] == "slack.example.com"
    ]
    slack_text = slack_requests[0].content.decode("utf-8")
    assert "vault-secret-9876" not in slack_text
    assert "vault leak [REDACTED]" in slack_text

    # A different event type excludes event-filtered rules; only the two
    # wildcard-event channels (slack_vault, broken_vault) respond.
    capture.requests.clear()
    unrelated = await dispatcher.dispatch_workspace_event(
        db_session,
        workspace_id=workspace.id,
        event_type="unrelated.event",
        severity=Severity.CRITICAL,
        title="nothing",
        body="nothing",
    )
    assert sorted(item.provider for item in unrelated) == ["SLACK", "WEBHOOK"]
    assert len(capture.requests) == 1

    # A non-matching severity (INFO below HIGH) skips both min-severity rules.
    capture.requests.clear()
    low = await dispatcher.dispatch_workspace_event(
        db_session,
        workspace_id=workspace.id,
        event_type="finding.confirmed",
        severity=Severity.INFO,
        title="low",
        body="low",
    )
    assert sorted(item.provider for item in low) == ["SLACK", "WEBHOOK"]
    assert len(capture.requests) == 1
