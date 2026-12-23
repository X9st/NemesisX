"""Secret redaction helpers for notification payloads, logs and archives.

Every string that leaves the control plane through a notification channel or
an archive bundle passes through these helpers first.  The redaction is
defence-in-depth: callers must still avoid putting credentials into messages,
but if they do, the common shapes (Bearer/Basic headers, query/form secret
parameters, well-known token prefixes, URL userinfo and literal secrets) are
replaced with ``[REDACTED]``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

REDACTED = "[REDACTED]"

_MIN_LITERAL_SECRET_LEN = 4

_URL_USERINFO_RE = re.compile(r"(?i)\b(https?://)([^/\s@]+)@")
_QUERY_SECRET_RE = re.compile(
    r"(?i)\b(access_token|refresh_token|id_token|token|secret|password|passwd"
    r"|api_key|apikey|sign|key)=([^&\s\"'#]+)"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer)\s+([A-Za-z0-9\-._~+/]+=*)")
_JSON_SECRET_RE = re.compile(
    r'(?i)("(?:access_token|refresh_token|id_token|token|password|passwd|secret'
    r'|api_key|apikey|authorization|cookie|session)"\s*:\s*")([^"]*)(")'
)
_SENSITIVE_HEADER_RE = re.compile(
    r"(?i)\b(set-cookie|cookie|x-auth-token|x-access-token|x-session-token|x-token)"
    r"\s*:\s*[^\n|]+"
)
_BASIC_RE = re.compile(r"(?i)\b(basic)\s+([A-Za-z0-9+/]+=*)")
_TOKEN_SHAPE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{16,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)

# Keys whose *values* carry credentials and must always be masked wholesale.
EXACT_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
        "apikey",
        "password",
        "passwd",
        "secret",
        "client_secret",
        "access_token",
        "refresh_token",
        "id_token",
        "private_key",
        "credential",
        "credentials",
        "session",
    }
)
# Token accounting keys are not credentials and must stay readable.
SAFE_TOKEN_KEYS: frozenset[str] = frozenset(
    {
        "token_usage",
        "prompt_tokens",
        "completion_tokens",
        "cached_tokens",
        "input_tokens",
        "output_tokens",
        "total_tokens",
    }
)
_SENSITIVE_KEY_SUFFIXES = ("_secret", "_password", "_token")


def is_sensitive_key(key: str) -> bool:
    """Return True when a mapping key names a credential-bearing field."""
    norm = key.strip().lower()
    if norm in SAFE_TOKEN_KEYS:
        return False
    if norm in EXACT_SENSITIVE_KEYS:
        return True
    hyphenated = norm.replace("-", "_")
    return norm.endswith(_SENSITIVE_KEY_SUFFIXES) or hyphenated.endswith(
        _SENSITIVE_KEY_SUFFIXES
    )


def redact_text(text: str, secrets: Sequence[str] = ()) -> str:
    """Redact literal secrets and well-known credential shapes from ``text``."""
    if not text:
        return text
    result = text
    literals = sorted(
        {
            secret
            for secret in secrets
            if isinstance(secret, str) and len(secret) >= _MIN_LITERAL_SECRET_LEN
        },
        key=len,
        reverse=True,
    )
    for literal in literals:
        result = result.replace(literal, REDACTED)
    result = _URL_USERINFO_RE.sub(lambda m: f"{m.group(1)}{REDACTED}@", result)
    result = _QUERY_SECRET_RE.sub(lambda m: f"{m.group(1)}={REDACTED}", result)
    result = _JSON_SECRET_RE.sub(lambda m: f"{m.group(1)}{REDACTED}{m.group(3)}", result)
    result = _SENSITIVE_HEADER_RE.sub(lambda m: f"{m.group(1)}: {REDACTED}", result)
    result = _BEARER_RE.sub(lambda m: f"{m.group(1)} {REDACTED}", result)
    result = _BASIC_RE.sub(lambda m: f"{m.group(1)} {REDACTED}", result)
    for pattern in _TOKEN_SHAPE_RES:
        result = pattern.sub(REDACTED, result)
    return result


def redact_mapping(value: Any, secrets: Sequence[str] = ()) -> Any:
    """Return a deep copy of ``value`` with credential keys and text redacted."""
    if isinstance(value, Mapping):
        redacted: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = raw_key if isinstance(raw_key, str) else str(raw_key)
            if is_sensitive_key(key):
                redacted[key] = REDACTED
            else:
                redacted[key] = redact_mapping(item, secrets)
        return redacted
    if isinstance(value, (list, tuple)):
        return [redact_mapping(item, secrets) for item in value]
    if isinstance(value, str):
        return redact_text(value, secrets)
    return value
