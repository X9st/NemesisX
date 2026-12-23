"""Lightweight auth/session state: header merge, cookie jar and token capture."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from app.notify.redaction import REDACTED

_MAX_ORIGINS = 20
_MAX_COOKIES_PER_ORIGIN = 40
_MAX_HEADERS_PER_ORIGIN = 20
_MAX_VALUE_CHARS = 4096
_MAX_BODY_SCAN_CHARS = 200_000

_TOKEN_KEYS = (
    "access_token",
    "accesstoken",
    "id_token",
    "idtoken",
    "session_token",
    "sessiontoken",
    "token",
    "jwt",
)
_AUTH_RESPONSE_HEADERS = (
    "authorization",
    "x-auth-token",
    "x-access-token",
    "x-token",
    "x-session-token",
)
_SET_COOKIE_SPLIT_RE = re.compile(r",\s*(?=[^;,=\s]+=[^;,]+)")


class SessionState(BaseModel):
    """Origin-scoped cookies and auth headers persisted in branch snapshots."""

    model_config = ConfigDict(extra="ignore")

    # origin -> cookie name -> value
    cookies: dict[str, dict[str, str]] = Field(default_factory=dict)
    # origin -> header name -> value (e.g. Authorization / X-Token)
    auth_headers: dict[str, dict[str, str]] = Field(default_factory=dict)


def origin_for(url: str) -> str:
    """Return the normalized ``scheme://host[:port]`` origin for ``url``."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in {"http", "https"} or not host:
        return ""
    try:
        port = parts.port
    except ValueError:
        port = None
    default_port = 80 if scheme == "http" else 443
    netloc = host if port in (None, default_port) else f"{host}:{port}"
    return f"{scheme}://{netloc}"


def ensure_session_state(state: Any) -> SessionState:
    if isinstance(state, SessionState):
        return state
    if isinstance(state, dict):
        try:
            return SessionState.model_validate(state)
        except ValueError:
            return SessionState()
    return SessionState()


def _prune_origins(state: SessionState, new_origin: str) -> None:
    known = list(dict.fromkeys([*state.cookies.keys(), *state.auth_headers.keys()]))
    if new_origin in known:
        return
    while len(known) >= _MAX_ORIGINS:
        stale = known.pop(0)
        state.cookies.pop(stale, None)
        state.auth_headers.pop(stale, None)


def merge_outbound_headers(
    url: str,
    explicit_headers: Mapping[str, Any] | None,
    *,
    auth_context: Mapping[str, Any] | None = None,
    session_state: Any = None,
) -> dict[str, str]:
    """Merge explicit request headers with task auth_context and session state.

    Precedence for the same header name: explicit request header > auth_context
    > origin-scoped session header.  Auto cookies are only attached when neither
    explicit headers nor auth_context already carry a Cookie header.
    """
    explicit = {str(k): str(v) for k, v in (explicit_headers or {}).items()}
    explicit_lower = {key.lower() for key in explicit}
    state = ensure_session_state(session_state)
    origin = origin_for(url)
    candidates: dict[str, tuple[str, str]] = {}

    if origin:
        for name, value in (state.auth_headers.get(origin) or {}).items():
            key = str(name).strip()
            if key and key.lower() not in explicit_lower:
                candidates[key.lower()] = (key, str(value))

    for name, value in (auth_context or {}).items():
        key = str(name).strip()
        if key and key.lower() not in explicit_lower:
            candidates[key.lower()] = (key, str(value))

    if origin and "cookie" not in explicit_lower and "cookie" not in candidates:
        cookies = state.cookies.get(origin) or {}
        if cookies:
            header = "; ".join(f"{name}={value}" for name, value in cookies.items())
            candidates["cookie"] = ("Cookie", header)

    merged = {name: value for name, value in candidates.values()}
    merged.update(explicit)
    return merged


def _split_set_cookie(raw: str) -> list[str]:
    return [part.strip() for part in _SET_COOKIE_SPLIT_RE.split(raw) if part.strip()]


def _find_token(value: Any, depth: int = 0) -> str | None:
    if depth > 4:
        return None
    if isinstance(value, dict):
        for wanted in _TOKEN_KEYS:
            for key, item in value.items():
                if str(key).strip().lower() != wanted:
                    continue
                if isinstance(item, str):
                    token = item.strip()
                    if 4 <= len(token) <= _MAX_VALUE_CHARS and token != REDACTED:
                        return token
        for item in value.values():
            found = _find_token(item, depth + 1)
            if found:
                return found
    elif isinstance(value, list):
        for item in value[:10]:
            found = _find_token(item, depth + 1)
            if found:
                return found
    return None


def absorb_session_response(
    snapshot: Any,
    *,
    url: str,
    headers: Mapping[str, Any] | None,
    body: str,
) -> bool:
    """Update ``snapshot.session_state`` from Set-Cookie headers / token JSON."""
    origin = origin_for(url)
    if not origin:
        return False
    state = ensure_session_state(getattr(snapshot, "session_state", None))
    _prune_origins(state, origin)
    changed = False

    lower_headers = {
        str(key).strip().lower(): value for key, value in (headers or {}).items()
    }
    set_cookie_raw = lower_headers.get("set-cookie")
    if isinstance(set_cookie_raw, list):
        set_cookie_values = [str(item) for item in set_cookie_raw]
    elif set_cookie_raw is not None:
        set_cookie_values = [str(set_cookie_raw)]
    else:
        set_cookie_values = []
    for raw in set_cookie_values:
        for segment in _split_set_cookie(raw):
            pair = segment.split(";", 1)[0].strip()
            if "=" not in pair:
                continue
            name, value = (part.strip() for part in pair.split("=", 1))
            if not name or len(name) > 128 or len(value) > _MAX_VALUE_CHARS:
                continue
            bucket = state.cookies.setdefault(origin, {})
            if len(bucket) >= _MAX_COOKIES_PER_ORIGIN and name not in bucket:
                bucket.pop(next(iter(bucket)), None)
            if bucket.get(name) != value:
                bucket[name] = value
                changed = True

    origin_headers = state.auth_headers.setdefault(origin, {})
    for header_name in _AUTH_RESPONSE_HEADERS:
        raw_header = lower_headers.get(header_name)
        if raw_header is None:
            continue
        value = str(raw_header).strip()
        if not value or len(value) > _MAX_VALUE_CHARS or value == REDACTED:
            continue
        canonical = "-".join(part.capitalize() for part in header_name.split("-"))
        if origin_headers.get(canonical) != value:
            if len(origin_headers) >= _MAX_HEADERS_PER_ORIGIN:
                origin_headers.pop(next(iter(origin_headers)), None)
            origin_headers[canonical] = value
            changed = True

    text = (body or "").strip()
    if text and len(text) <= _MAX_BODY_SCAN_CHARS and text[:1] in {"{", "["}:
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            parsed = None
        token = _find_token(parsed)
        if token and origin_headers.get("Authorization") != f"Bearer {token}":
            origin_headers["Authorization"] = f"Bearer {token}"
            changed = True

    if not state.cookies.get(origin):
        state.cookies.pop(origin, None)
    if not origin_headers:
        state.auth_headers.pop(origin, None)
    snapshot.session_state = state
    return changed


def redact_session_state(value: Any) -> dict[str, Any]:
    """Return a display-safe copy with all cookie/header values masked."""
    state = ensure_session_state(value)
    return {
        "cookies": {
            str(origin): {str(name): REDACTED for name in cookies}
            for origin, cookies in state.cookies.items()
        },
        "auth_headers": {
            str(origin): {str(name): REDACTED for name in headers}
            for origin, headers in state.auth_headers.items()
        },
    }
