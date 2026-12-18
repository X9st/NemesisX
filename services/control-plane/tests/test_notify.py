"""Tests for notification redaction, SSRF protection and channel delivery."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest

from app.domain.enums import NotificationChannelType
from app.notify import (
    NotificationDispatcher,
    SSRFError,
    is_forbidden_ip,
    redact_mapping,
    redact_text,
    resolve_and_validate_url,
    safe_request,
)
from app.notify.ssrf import ResolvedTarget

PUBLIC_IP = "93.184.216.34"

_DNS: dict[str, list[str]] = {
    "hooks.example.com": [PUBLIC_IP],
    "feishu.example.com": [PUBLIC_IP],
    "dingtalk.example.com": [PUBLIC_IP],
    "wecom.example.com": [PUBLIC_IP],
    "slack.example.com": [PUBLIC_IP],
    "webhook.example.com": [PUBLIC_IP],
    "smtp.example.com": [PUBLIC_IP],
    "loopback.example.com": ["127.0.0.1"],
    "private.example.com": ["10.0.0.5"],
    "mixed.example.com": [PUBLIC_IP, "192.168.1.10"],
    "garbage.example.com": ["not-an-ip"],
    "empty.example.com": [],
}


async def fake_resolver(host: str, port: int) -> list[str]:
    del port
    if host in _DNS:
        return list(_DNS[host])
    raise AssertionError(f"unexpected host resolution request: {host}")


class Capture:
    """MockTransport handler recording requests and returning a fixed status."""

    def __init__(self, status_code: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.status_code = status_code

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status_code, json={"ok": True})


# --------------------------------------------------------------------- redact


def test_redact_text_literals_and_patterns() -> None:
    assert redact_text("password is hunter2", ["hunter2"]) == "password is [REDACTED]"
    # Secrets shorter than 4 characters are not literal-redacted.
    assert redact_text("abc", ["abc"]) == "abc"
    # Longest literal first avoids leaving a suffix behind.
    assert redact_text("abcdef", ["abc", "abcdef"]) == "[REDACTED]"

    bearer = redact_text("Authorization: Bearer eyJhbGciOi.secret-token")
    assert bearer == "Authorization: Bearer [REDACTED]"
    assert redact_text("Bearer abc123DEF") == "Bearer [REDACTED]"
    assert redact_text("Basic dXNlcjpwYXNz") == "Basic [REDACTED]"

    url = redact_text("https://api.example.com/v1?access_token=abc123&x=1")
    assert "access_token=[REDACTED]" in url
    assert "x=1" in url
    assert "abc123" not in url
    assert (
        redact_text("password=hunter2&sign=deadbeef&user=bob")
        == "password=[REDACTED]&sign=[REDACTED]&user=bob"
    )

    for token in (
        "sk-abcdefgh12345678",
        "ghp_abcdefghijklmnop1234",
        "xoxb-12345678-abcdefgh",
        "AKIAIOSFODNN7EXAMPLE",
    ):
        redacted = redact_text(f"leaked {token} here")
        assert token not in redacted
        assert "[REDACTED]" in redacted

    assert (
        redact_text("https://user:pass@host.example.com/path")
        == "https://[REDACTED]@host.example.com/path"
    )


def test_redact_mapping_nested_and_preserves_non_secrets() -> None:
    raw: dict[str, Any] = {
        "headers": {
            "Authorization": "Bearer abcdefgh",
            "Cookie": "sid=1",
            "X-Trace": "ok",
        },
        "password": "hunter2",
        "client_secret": "s3cr3t",
        "nested": [{"access_token": "abc", "note": "Bearer zzzzyyyy"}],
        "token_usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        "safe": "literal supersecret here",
    }
    out = redact_mapping(raw, ["supersecret"])
    assert out["headers"]["Authorization"] == "[REDACTED]"
    assert out["headers"]["Cookie"] == "[REDACTED]"
    assert out["headers"]["X-Trace"] == "ok"
    assert out["password"] == "[REDACTED]"
    assert out["client_secret"] == "[REDACTED]"
    assert out["nested"][0]["access_token"] == "[REDACTED]"
    assert out["nested"][0]["note"] == "Bearer [REDACTED]"
    assert out["token_usage"] == {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
    }
    assert out["safe"] == "literal [REDACTED] here"
    # The original mapping is never mutated.
    assert raw["password"] == "hunter2"


# ------------------------------------------------------------------------ SSRF


def test_is_forbidden_ip_table() -> None:
    import ipaddress

    for value in (
        "127.0.0.1",
        "10.1.2.3",
        "172.16.5.4",
        "192.168.0.10",
        "169.254.169.254",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
    ):
        assert is_forbidden_ip(ipaddress.ip_address(value)) is True, value
    assert is_forbidden_ip(ipaddress.ip_address(PUBLIC_IP)) is False
    assert is_forbidden_ip(ipaddress.ip_address("2606:2800:220:1:248:1893:25c8:1946")) is False


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://localhost/",
        "http://api.localhost/",
        "http://db.local/",
        "http://metadata.internal/",
        "http://metadata.google.internal/",
        "http://metadata/",
        "https://user:pass@hooks.example.com/",
        "file:///etc/passwd",
        "ftp://hooks.example.com/",
        "http:///nohost",
        "http://loopback.example.com/",
        "http://private.example.com/",
        "http://mixed.example.com/",
        "http://empty.example.com/",
        "http://garbage.example.com/",
        "",
        "   ",
    ],
)
async def test_resolve_and_validate_url_rejects_forbidden(url: str) -> None:
    with pytest.raises(SSRFError):
        await resolve_and_validate_url(url, resolver=fake_resolver)


async def test_resolve_and_validate_url_allows_public_target() -> None:
    target = await resolve_and_validate_url(
        "https://hooks.example.com/notify?x=1", resolver=fake_resolver
    )
    assert isinstance(target, ResolvedTarget)
    assert target.scheme == "https"
    assert target.host == "hooks.example.com"
    assert target.port == 443
    assert target.path_and_query == "/notify?x=1"
    assert target.resolved_ips == (PUBLIC_IP,)
    assert target.connect_ip == PUBLIC_IP

    default_http = await resolve_and_validate_url(
        "http://hooks.example.com", resolver=fake_resolver
    )
    assert default_http.port == 80
    assert default_http.path_and_query == "/"

    # allow_private opts out of the forbidden-IP check for trusted tooling.
    allowed = await resolve_and_validate_url(
        "http://10.0.0.1/", allow_private=True
    )
    assert allowed.connect_ip == "10.0.0.1"


async def test_safe_request_pins_ip_keeps_host_header_and_sni() -> None:
    capture = Capture()
    response = await safe_request(
        "POST",
        "https://hooks.example.com/notify?x=1",
        json_body={"hello": "world"},
        headers={"X-Trace": "abc"},
        resolver=fake_resolver,
        transport=httpx.MockTransport(capture.handle),
        timeout=5.0,
    )
    assert response.status_code == 200
    request = capture.requests[0]
    assert request.method == "POST"
    assert request.url.host == PUBLIC_IP
    assert request.url.path == "/notify"
    assert request.url.params.get("x") == "1"
    assert request.headers["host"] == "hooks.example.com"
    assert request.headers["x-trace"] == "abc"
    assert request.extensions.get("sni_hostname") == "hooks.example.com"
    assert json.loads(request.content) == {"hello": "world"}


async def test_safe_request_non_default_port_and_no_redirect() -> None:
    capture = Capture(status_code=302)
    response = await safe_request(
        "GET",
        "https://hooks.example.com:8443/hook",
        resolver=fake_resolver,
        transport=httpx.MockTransport(capture.handle),
    )
    assert response.status_code == 302
    assert len(capture.requests) == 1
    request = capture.requests[0]
    assert request.url.port == 8443
    assert request.url.host == PUBLIC_IP
    assert request.headers["host"] == "hooks.example.com:8443"


# --------------------------------------------------------------------- providers


async def test_feishu_payload_and_signature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.notify.providers.time.time", lambda: 1700000000.0)
    capture = Capture()
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.FEISHU,
        config={
            "webhook_url": "https://feishu.example.com/hook",
            "secret": "feishu-secret",
        },
        text="alert token abcdef123456",
        secrets=["abcdef123456"],
    )
    assert result.ok is True
    assert result.provider == "FEISHU"
    assert result.status_code == 200
    request = capture.requests[0]
    assert request.url.host == PUBLIC_IP
    assert request.headers["host"] == "feishu.example.com"
    body = json.loads(request.content)
    assert body["msg_type"] == "text"
    assert body["content"] == {"text": "alert token [REDACTED]"}
    assert body["timestamp"] == "1700000000"
    expected = base64.b64encode(
        hmac.new(
            b"1700000000\nfeishu-secret", digestmod=hashlib.sha256
        ).digest()
    ).decode()
    assert body["sign"] == expected


async def test_dingtalk_payload_and_query_signature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.notify.providers.time.time", lambda: 1700000000.0)
    capture = Capture()
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.DINGTALK,
        config={
            "webhook_url": (
                "https://dingtalk.example.com/robot/send?access_token=tok-123456"
            ),
            "secret": "ding-secret",
        },
        text="hello",
    )
    assert result.ok is True
    request = capture.requests[0]
    assert request.url.host == PUBLIC_IP
    params = request.url.params
    assert params.get("access_token") == "tok-123456"
    assert params.get("timestamp") == "1700000000000"
    expected = base64.urlsafe_b64encode(
        hmac.new(
            b"ding-secret", b"1700000000000\nding-secret", hashlib.sha256
        ).digest()
    ).decode()
    assert params.get("sign") == expected
    assert json.loads(request.content) == {
        "msgtype": "text",
        "text": {"content": "hello"},
    }


async def test_wecom_and_slack_payloads() -> None:
    capture = Capture()
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    wecom = await dispatcher.send(
        channel_type=NotificationChannelType.WECOM,
        config={"webhook_url": "https://wecom.example.com/hook"},
        text="hello",
    )
    assert wecom.ok is True
    assert json.loads(capture.requests[0].content) == {
        "msgtype": "markdown",
        "markdown": {"content": "hello"},
    }
    slack = await dispatcher.send(
        channel_type=NotificationChannelType.SLACK,
        config={"webhook_url": "https://slack.example.com/hook"},
        text="hello",
    )
    assert slack.ok is True
    assert json.loads(capture.requests[1].content) == {"text": "hello"}


async def test_webhook_custom_method_headers_and_redacted_payload() -> None:
    capture = Capture()
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.WEBHOOK,
        config={
            "url": "https://webhook.example.com/hook",
            "method": "put",
            "headers": {"X-Custom": "v"},
        },
        text="Bearer supersecrettoken",
        payload={
            "api_key": "sk-1234567890",
            "detail": "Authorization: Bearer abcdefgh",
        },
    )
    assert result.ok is True
    request = capture.requests[0]
    assert request.method == "PUT"
    assert request.headers["x-custom"] == "v"
    body = json.loads(request.content)
    assert body["text"] == "Bearer [REDACTED]"
    assert body["payload"] == {
        "api_key": "[REDACTED]",
        "detail": "Authorization: Bearer [REDACTED]",
    }


async def test_non_2xx_response_is_failure() -> None:
    capture = Capture(status_code=500)
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.SLACK,
        config={"webhook_url": "https://slack.example.com/hook"},
        text="hi",
        secrets=["supersecret"],
    )
    assert result.ok is False
    assert result.status_code == 500
    assert result.error == "HTTP 500"
    assert "supersecret" not in (result.error or "")


async def test_ssrf_failure_is_reported_without_network_or_secret_leak() -> None:
    capture = Capture()
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.FEISHU,
        config={
            "webhook_url": "https://loopback.example.com/hook",
            "secret": "verysecretvalue",
        },
        text="text",
        secrets=["supersecret"],
    )
    assert result.ok is False
    assert result.provider == "FEISHU"
    assert result.status_code is None
    assert capture.requests == []
    error = result.error or ""
    assert error
    assert "supersecret" not in error
    assert "verysecretvalue" not in error


async def test_missing_webhook_url_fails() -> None:
    capture = Capture()
    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, transport=httpx.MockTransport(capture.handle)
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.FEISHU, config={}, text="hello"
    )
    assert result.ok is False
    assert "webhook_url" in (result.error or "")
    assert capture.requests == []


async def test_email_delivery_uses_injected_sender_and_redacts() -> None:
    calls: list[dict[str, object]] = []

    async def fake_sender(**kwargs: object) -> None:
        calls.append(kwargs)

    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, smtp_sender=fake_sender
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.EMAIL,
        config={
            "host": "smtp.example.com",
            "from_addr": "noreply@example.com",
            "to_addrs": "a@example.com, b@example.com",
            "username": "mailer",
        },
        text="password=hunter2 leaked",
        secrets=["mail-password-9999"],
    )
    assert result.ok is True
    assert result.provider == "EMAIL"
    call = calls[0]
    assert call["host"] == "smtp.example.com"
    assert call["port"] == 587
    assert call["to_addrs"] == ["a@example.com", "b@example.com"]
    assert call["from_addr"] == "noreply@example.com"
    assert call["username"] == "mailer"
    assert call["password"] == "mail-password-9999"
    assert call["body"] == "password=[REDACTED] leaked"


async def test_email_private_smtp_host_rejected() -> None:
    calls: list[dict[str, object]] = []

    async def fake_sender(**kwargs: object) -> None:
        calls.append(kwargs)

    dispatcher = NotificationDispatcher(
        resolver=fake_resolver, smtp_sender=fake_sender
    )
    result = await dispatcher.send(
        channel_type=NotificationChannelType.EMAIL,
        config={
            "host": "private.example.com",
            "from_addr": "noreply@example.com",
            "to_addrs": ["a@example.com"],
        },
        text="hello",
    )
    assert result.ok is False
    assert calls == []
    assert result.error is not None
