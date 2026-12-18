"""Consistent v1 response envelope: {"data": ..., "meta": {...}}."""

from __future__ import annotations

from typing import Any


def pagination_meta(*, total: int, limit: int, offset: int) -> dict[str, Any]:
    """Build the pagination block embedded in envelope meta."""
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + limit < total,
    }


def envelope(
    data: Any,
    request_id: str,
    *,
    pagination: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Wrap a payload in the standard NemesisX response envelope."""
    meta: dict[str, Any] = {"request_id": request_id}
    if pagination is not None:
        meta["pagination"] = pagination
    return {"data": data, "meta": meta}
