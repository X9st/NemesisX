"""Serialization helpers for checkpoint events."""

from __future__ import annotations

from typing import Any

from app.domain.models.engagement import CheckpointNode
from app.events.types import utc_now_iso


def checkpoint_event_data(node: CheckpointNode) -> dict[str, Any]:
    """Serialize a checkpoint node for the ``checkpoint.created`` event."""
    created_at = node.created_at
    snapshot = node.state_snapshot if isinstance(node.state_snapshot, dict) else {}
    return {
        "id": str(node.id),
        "engagement_id": str(node.engagement_id),
        "parent_id": str(node.parent_id) if node.parent_id is not None else None,
        "branch_name": node.branch_name,
        "node_type": node.node_type.value,
        "state_snapshot": node.state_snapshot,
        "payload": node.payload,
        "token_usage": {
            "input_tokens": int(snapshot.get("branch_input_tokens", 0) or 0),
            "cached_tokens": int(snapshot.get("branch_cached_tokens", 0) or 0),
            "output_tokens": int(snapshot.get("branch_output_tokens", 0) or 0),
            "total_tokens": int(snapshot.get("branch_token_usage", 0) or 0),
        },
        "created_at": created_at.isoformat() if created_at is not None else utc_now_iso(),
    }
