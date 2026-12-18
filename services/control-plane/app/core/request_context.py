"""Request-scoped context helpers (request id propagation)."""

from __future__ import annotations

import uuid

from starlette.requests import Request

REQUEST_ID_HEADER = "X-Request-ID"
_MAX_INCOMING_ID_LENGTH = 64


def _is_safe_request_id(value: str) -> bool:
    return bool(value) and len(value) <= _MAX_INCOMING_ID_LENGTH and all(
        ch.isalnum() or ch in "-_." for ch in value
    )


def resolve_request_id(request: Request) -> str:
    """Return the request id for this request, generating one if needed."""
    existing = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    request_id = incoming if _is_safe_request_id(incoming) else str(uuid.uuid4())
    request.state.request_id = request_id
    return request_id


def get_request_id(request: Request) -> str:
    """Read the request id previously stored by the middleware."""
    return resolve_request_id(request)
