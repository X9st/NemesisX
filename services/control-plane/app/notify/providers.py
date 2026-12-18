"""Notification channel delivery (Feishu, DingTalk, WeCom, Slack, webhook, email).

Every outgoing request is SSRF-validated and IP-pinned through
:mod:`app.notify.ssrf`; every message, payload and error string is redacted
through :mod:`app.notify.redaction` before it leaves the process.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import smtplib
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import VaultCipher, get_vault_cipher
from app.domain.enums import NotificationChannelType, Severity
from app.domain.models.identity import SecretVault
from app.domain.models.infra import NotificationChannel, NotificationRule
from app.notify.redaction import redact_mapping, redact_text
from app.notify.ssrf import Resolver, SSRFError, is_forbidden_ip, resolve_host_ips, safe_request

SmtpSender = Callable[..., Awaitable[None]]

_HTTP_CHANNELS: frozenset[NotificationChannelType] = frozenset(
    {
        NotificationChannelType.FEISHU,
        NotificationChannelType.DINGTALK,
        NotificationChannelType.WECOM,
        NotificationChannelType.SLACK,
        NotificationChannelType.WEBHOOK,
    }
)
_SMTP_PORTS: frozenset[int] = frozenset({25, 465, 587, 2525})
_SEVERITY_RANK: dict[Severity, int] = {
    Severity.CRITICAL: 4,
    Severity.HIGH: 3,
    Severity.MEDIUM: 2,
    Severity.LOW: 1,
    Severity.INFO: 0,
}
_MAX_MESSAGE_CHARS = 3500
_MAX_ERROR_CHARS = 500


@dataclass(slots=True)
class DeliveryResult:
    """Outcome of one notification channel delivery attempt."""

    ok: bool
    provider: str
    status_code: int | None = None
    error: str | None = None


def _feishu_sign(timestamp: str, secret: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(
        string_to_sign.encode("utf-8"), digestmod=hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def _dingtalk_sign(timestamp_ms: str, secret: str) -> str:
    string_to_sign = f"{timestamp_ms}\n{secret}"
    digest = hmac.new(
        secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def _append_query(url: str, params: Mapping[str, str]) -> str:
    base = url.partition("#")[0]
    query = urlencode(dict(params))
    separator = "&" if urlsplit(base).query else "?"
    return f"{base}{separator}{query}"


def _require_str(config: Mapping[str, Any], key: str) -> str:
    value = config.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"channel config is missing {key}")
    return value.strip()


def _collect_secret_strings(value: Any, out: list[str]) -> None:
    if isinstance(value, str):
        if value and value not in out:
            out.append(value)
    elif isinstance(value, Mapping):
        for item in value.values():
            _collect_secret_strings(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_secret_strings(item, out)


def _smtp_send_sync(
    host: str,
    port: int,
    use_tls: bool,
    username: str | None,
    password: str | None,
    from_addr: str,
    to_addrs: list[str],
    subject: str,
    body: str,
    timeout: float,
) -> None:
    message = EmailMessage()
    message["From"] = from_addr
    message["To"] = ", ".join(to_addrs)
    message["Subject"] = subject
    message.set_content(body)

    client: smtplib.SMTP
    if port == 465:
        client = smtplib.SMTP_SSL(host, port, timeout=timeout)
    else:
        client = smtplib.SMTP(host, port, timeout=timeout)
    try:
        if port != 465:
            client.ehlo()
            if use_tls:
                client.starttls()
                client.ehlo()
        if username and password:
            client.login(username, password)
        client.send_message(message)
    finally:
        try:
            client.quit()
        except Exception:  # pragma: no cover - best-effort connection teardown
            client.close()


class NotificationDispatcher:
    """Deliver notifications and fan out workspace events to bound channels."""

    def __init__(
        self,
        timeout: float = 10.0,
        resolver: Resolver | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        smtp_sender: SmtpSender | None = None,
        vault_cipher: VaultCipher | None = None,
    ) -> None:
        self._timeout = timeout
        self._resolver = resolver
        self._transport = transport
        self._smtp_sender = smtp_sender
        self._vault_cipher = vault_cipher

    # ------------------------------------------------------------------ send

    async def send(
        self,
        *,
        channel_type: NotificationChannelType | str,
        config: Mapping[str, Any],
        text: str,
        payload: Mapping[str, Any] | None = None,
        secrets: Sequence[str] = (),
    ) -> DeliveryResult:
        """Deliver one notification; never raises, always returns a result."""
        try:
            ctype = NotificationChannelType(channel_type)
        except ValueError:
            return DeliveryResult(
                ok=False,
                provider=str(channel_type),
                error="unsupported notification channel type",
            )
        provider = ctype.value
        cfg: Mapping[str, Any] = config if isinstance(config, Mapping) else {}
        collected: list[str] = [s for s in secrets if isinstance(s, str) and s]
        for key in ("secret", "password", "token"):
            value = cfg.get(key)
            if isinstance(value, str) and value and value not in collected:
                collected.append(value)
        try:
            safe_text = redact_text(text, collected)
            safe_payload = redact_mapping(
                dict(payload) if payload is not None else {}, collected
            )
            if ctype is NotificationChannelType.EMAIL:
                return await self._send_email(cfg, safe_text, collected)
            if ctype in _HTTP_CHANNELS:
                return await self._send_http(ctype, cfg, safe_text, safe_payload)
            raise ValueError("unsupported notification channel type")
        except Exception as exc:
            detail = redact_text(f"{type(exc).__name__}: {exc}", collected)
            return DeliveryResult(
                ok=False, provider=provider, error=detail[:_MAX_ERROR_CHARS]
            )

    async def _send_http(
        self,
        ctype: NotificationChannelType,
        config: Mapping[str, Any],
        safe_text: str,
        safe_payload: Any,
    ) -> DeliveryResult:
        provider = ctype.value
        headers: dict[str, str] | None = None
        method = "POST"
        body: dict[str, Any]
        if ctype is NotificationChannelType.FEISHU:
            url = _require_str(config, "webhook_url")
            body = {"msg_type": "text", "content": {"text": safe_text}}
            secret = config.get("secret")
            if isinstance(secret, str) and secret:
                timestamp = str(int(time.time()))
                body["timestamp"] = timestamp
                body["sign"] = _feishu_sign(timestamp, secret)
        elif ctype is NotificationChannelType.DINGTALK:
            url = _require_str(config, "webhook_url")
            body = {"msgtype": "text", "text": {"content": safe_text}}
            secret = config.get("secret")
            if isinstance(secret, str) and secret:
                timestamp_ms = str(int(time.time() * 1000))
                sign = _dingtalk_sign(timestamp_ms, secret)
                url = _append_query(
                    url, {"timestamp": timestamp_ms, "sign": sign}
                )
        elif ctype is NotificationChannelType.WECOM:
            url = _require_str(config, "webhook_url")
            body = {"msgtype": "markdown", "markdown": {"content": safe_text}}
        elif ctype is NotificationChannelType.SLACK:
            url = _require_str(config, "webhook_url")
            body = {"text": safe_text}
        elif ctype is NotificationChannelType.WEBHOOK:
            raw_url = config.get("url") or config.get("webhook_url")
            if not isinstance(raw_url, str) or not raw_url.strip():
                raise ValueError("webhook channel requires url")
            url = raw_url.strip()
            method = str(config.get("method") or "POST").upper()
            raw_headers = config.get("headers")
            if isinstance(raw_headers, Mapping):
                headers = {str(k): str(v) for k, v in raw_headers.items()}
            body = {"text": safe_text, "payload": safe_payload}
        else:
            raise ValueError(f"unsupported channel type {provider}")

        response = await safe_request(
            method,
            url,
            json_body=body,
            headers=headers,
            timeout=self._timeout,
            resolver=self._resolver,
            transport=self._transport,
        )
        if 200 <= response.status_code < 300:
            return DeliveryResult(
                ok=True, provider=provider, status_code=response.status_code
            )
        return DeliveryResult(
            ok=False,
            provider=provider,
            status_code=response.status_code,
            error=f"HTTP {response.status_code}",
        )

    async def _send_email(
        self, config: Mapping[str, Any], safe_text: str, secrets: Sequence[str]
    ) -> DeliveryResult:
        host = _require_str(config, "host").strip()
        from_addr = _require_str(config, "from_addr")
        to_addrs: list[str] = []
        raw_to = config.get("to_addrs")
        if isinstance(raw_to, str):
            to_addrs = [part.strip() for part in raw_to.split(",") if part.strip()]
        elif isinstance(raw_to, (list, tuple)):
            to_addrs = [
                text for text in (str(part).strip() for part in raw_to) if text
            ]
        if not to_addrs:
            raise ValueError("email channel requires to_addrs")

        raw_port = config.get("port", 587)
        try:
            port = int(raw_port) if raw_port is not None else 587
        except (TypeError, ValueError) as exc:
            raise ValueError("email channel port is invalid") from exc
        if port not in _SMTP_PORTS:
            raise ValueError("email channel port must be 25, 465, 587 or 2525")
        use_tls = bool(config.get("use_tls", port == 465))
        raw_username = config.get("username")
        username = (
            raw_username
            if isinstance(raw_username, str) and raw_username
            else None
        )
        raw_password = config.get("password")
        password = (
            raw_password
            if isinstance(raw_password, str) and raw_password
            else (secrets[0] if secrets else None)
        )
        raw_subject = config.get("subject")
        subject = (
            raw_subject
            if isinstance(raw_subject, str) and raw_subject
            else "NemesisX notification"
        )

        resolved = await resolve_host_ips(host, port, self._resolver)
        for ip_text in resolved:
            if is_forbidden_ip(ipaddress.ip_address(ip_text)):
                raise SSRFError("SMTP host resolves to a forbidden address")

        if self._smtp_sender is not None:
            await self._smtp_sender(
                host=host,
                port=port,
                use_tls=use_tls,
                username=username,
                password=password,
                from_addr=from_addr,
                to_addrs=to_addrs,
                subject=subject,
                body=safe_text,
            )
        else:
            await asyncio.to_thread(
                _smtp_send_sync,
                host,
                port,
                use_tls,
                username,
                password,
                from_addr,
                to_addrs,
                subject,
                safe_text,
                self._timeout,
            )
        return DeliveryResult(ok=True, provider=NotificationChannelType.EMAIL.value)

    # ------------------------------------------------------- workspace event

    async def dispatch_workspace_event(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        event_type: str,
        severity: Severity | None,
        title: str,
        body: str,
        payload: Mapping[str, Any] | None = None,
    ) -> list[DeliveryResult]:
        """Fan an event out to every enabled channel with a matching rule."""
        channels = list(
            (
                await session.scalars(
                    select(NotificationChannel)
                    .where(
                        NotificationChannel.workspace_id == workspace_id,
                        NotificationChannel.deleted_at.is_(None),
                        NotificationChannel.is_enabled.is_(True),
                    )
                    .order_by(
                        NotificationChannel.created_at.asc(),
                        NotificationChannel.id.asc(),
                    )
                )
            ).all()
        )
        if not channels:
            return []
        rules = list(
            (
                await session.scalars(
                    select(NotificationRule).where(
                        NotificationRule.workspace_id == workspace_id,
                        NotificationRule.channel_id.in_([c.id for c in channels]),
                        NotificationRule.is_enabled.is_(True),
                    )
                )
            ).all()
        )
        rules_by_channel: dict[uuid.UUID, list[NotificationRule]] = {}
        for rule in rules:
            rules_by_channel.setdefault(rule.channel_id, []).append(rule)

        selected = [
            channel
            for channel in channels
            if any(
                _rule_matches(rule, event_type, severity)
                for rule in rules_by_channel.get(channel.id, [])
            )
        ]
        if not selected:
            return []

        message = f"[NemesisX] {title}\n{body}"[:_MAX_MESSAGE_CHARS]
        outcomes = await asyncio.gather(
            *[
                self._deliver_channel(
                    session,
                    channel,
                    workspace_id=workspace_id,
                    message=message,
                    payload=payload,
                )
                for channel in selected
            ],
            return_exceptions=True,
        )
        results: list[DeliveryResult] = []
        for channel, outcome in zip(selected, outcomes, strict=True):
            if isinstance(outcome, DeliveryResult):
                results.append(outcome)
            else:
                detail = redact_text(
                    f"{type(outcome).__name__}: {outcome}", ()
                )
                results.append(
                    DeliveryResult(
                        ok=False,
                        provider=channel.channel_type.value,
                        error=detail[:_MAX_ERROR_CHARS],
                    )
                )
        return results

    async def _deliver_channel(
        self,
        session: AsyncSession,
        channel: NotificationChannel,
        *,
        workspace_id: uuid.UUID,
        message: str,
        payload: Mapping[str, Any] | None,
    ) -> DeliveryResult:
        provider = channel.channel_type.value
        secrets: list[str] = []
        if channel.secret_vault_id is not None:
            try:
                secrets = await self._load_vault_secrets(
                    session,
                    workspace_id=workspace_id,
                    vault_id=channel.secret_vault_id,
                )
            except Exception as exc:
                detail = redact_text(f"{type(exc).__name__}: {exc}", ())
                return DeliveryResult(
                    ok=False,
                    provider=provider,
                    error=f"secret vault unavailable: {detail}"[:_MAX_ERROR_CHARS],
                )
        try:
            return await self.send(
                channel_type=channel.channel_type,
                config=channel.config_json or {},
                text=message,
                payload=payload,
                secrets=secrets,
            )
        except Exception as exc:
            detail = redact_text(f"{type(exc).__name__}: {exc}", secrets)
            return DeliveryResult(
                ok=False, provider=provider, error=detail[:_MAX_ERROR_CHARS]
            )

    async def _load_vault_secrets(
        self, session: AsyncSession, *, workspace_id: uuid.UUID, vault_id: uuid.UUID
    ) -> list[str]:
        vault = await session.scalar(
            select(SecretVault).where(
                SecretVault.id == vault_id,
                SecretVault.workspace_id == workspace_id,
                SecretVault.deleted_at.is_(None),
            )
        )
        if vault is None:
            raise ValueError("secret vault entry not found")
        cipher = self._vault_cipher or get_vault_cipher(
            get_settings().vault_master_key
        )
        parsed: Any = json.loads(cipher.decrypt(vault.encrypted_payload))
        values: list[str] = []
        _collect_secret_strings(parsed, values)
        return values


def _rule_matches(
    rule: NotificationRule, event_type: str, severity: Severity | None
) -> bool:
    event_types = list(rule.event_types or [])
    if event_types and event_type not in event_types:
        return False
    if rule.min_severity is None or severity is None:
        return True
    return _SEVERITY_RANK.get(severity, 0) >= _SEVERITY_RANK.get(rule.min_severity, 0)
