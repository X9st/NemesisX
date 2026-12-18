"""Notification delivery with mandatory SSRF protection and secret redaction."""

from __future__ import annotations

from app.notify.bridge import (
    AUTO_NOTIFY_EVENT_TYPES,
    NotificationBridge,
    NotificationMessage,
    build_notification,
)
from app.notify.providers import DeliveryResult, NotificationDispatcher
from app.notify.redaction import redact_mapping, redact_text
from app.notify.ssrf import (
    SSRFError,
    is_forbidden_ip,
    resolve_and_validate_url,
    safe_request,
)

__all__ = [
    "AUTO_NOTIFY_EVENT_TYPES",
    "DeliveryResult",
    "NotificationBridge",
    "NotificationMessage",
    "build_notification",
    "NotificationDispatcher",
    "SSRFError",
    "is_forbidden_ip",
    "redact_mapping",
    "redact_text",
    "resolve_and_validate_url",
    "safe_request",
]
