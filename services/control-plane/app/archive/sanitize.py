"""Sanitization of archived JSON documents and HTTP header mappings.

Archive export never writes credential material to disk: sensitive keys become
``[REDACTED]`` wholesale and every string passes through
:func:`app.notify.redaction.redact_text`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.notify.redaction import (
    EXACT_SENSITIVE_KEYS,
    REDACTED,
    SAFE_TOKEN_KEYS,
    redact_text,
)

MAX_SANITIZE_DEPTH = 32
TRUNCATED_VALUE = "[MAX_DEPTH]"

#: Exact key names whose values always carry credentials.
SENSITIVE_KEYS: frozenset[str] = frozenset(EXACT_SENSITIVE_KEYS | {"x-auth-token"})

_SENSITIVE_KEY_SUFFIXES = ("_token", "_secret", "_password")
_SENSITIVE_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "credential",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "private_key",
)

MASKED_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "x-auth-token",
    }
)


def is_sensitive_key(key: str) -> bool:
    """Return True when ``key`` names a credential-bearing JSON field."""
    norm = key.strip().lower()
    if norm in SAFE_TOKEN_KEYS:
        return False
    if norm in SENSITIVE_KEYS:
        return True
    hyphenated = norm.replace("-", "_")
    for variant in (norm, hyphenated):
        if variant.endswith(_SENSITIVE_KEY_SUFFIXES):
            return True
        if any(token in variant for token in _SENSITIVE_SUBSTRINGS):
            return True
    return False


def _sanitize(value: Any, depth: int) -> Any:
    if depth > MAX_SANITIZE_DEPTH:
        return TRUNCATED_VALUE
    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = raw_key if isinstance(raw_key, str) else str(raw_key)
            if is_sensitive_key(key):
                cleaned[key] = REDACTED
            else:
                cleaned[key] = _sanitize(item, depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, depth + 1) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def sanitize_obj(value: Any) -> Any:
    """Return a deep copy of ``value`` with sensitive data redacted."""
    return _sanitize(value, 0)


def sanitize_headers(headers: Mapping[str, Any]) -> dict[str, Any]:
    """Mask credential headers and redact the remaining header values."""
    sanitized: dict[str, Any] = {}
    for raw_key, value in headers.items():
        key = raw_key if isinstance(raw_key, str) else str(raw_key)
        if key.strip().lower() in MASKED_HEADERS:
            sanitized[key] = REDACTED
        elif isinstance(value, str):
            sanitized[key] = redact_text(value)
        else:
            sanitized[key] = value
    return sanitized
