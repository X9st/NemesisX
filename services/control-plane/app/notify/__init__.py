"""Notification delivery with mandatory SSRF protection and secret redaction."""

from __future__ import annotations

from app.notify.providers import DeliveryResult, NotificationDispatcher
from app.notify.redaction import redact_mapping, redact_text
from app.notify.ssrf import (
    SSRFError,
    is_forbidden_ip,
    resolve_and_validate_url,
    safe_request,
)

__all__ = [
    "DeliveryResult",
    "NotificationDispatcher",
    "SSRFError",
    "is_forbidden_ip",
    "redact_mapping",
    "redact_text",
    "resolve_and_validate_url",
    "safe_request",
]
