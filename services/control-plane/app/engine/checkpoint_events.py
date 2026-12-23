"""Serialization helpers for checkpoint events (with credential redaction)."""

from __future__ import annotations

from typing import Any

from app.domain.models.engagement import CheckpointNode
from app.engine.session_state import redact_session_state
from app.events.types import utc_now_iso
from app.notify.redaction import REDACTED, redact_mapping


def redact_checkpoint_snapshot(snapshot: Any) -> Any:
    """Redact auth/session credentials before snapshots leave the control plane."""
    if not isinstance(snapshot, dict):
        return snapshot
    copy = dict(snapshot)
    auth_context = copy.get("auth_context")
    if isinstance(auth_context, dict):
        copy["auth_context"] = {str(key): REDACTED for key in auth_context}
    if "session_state" in copy:
        copy["session_state"] = redact_session_state(copy.get("session_state"))
    return redact_mapping(copy)


def redact_checkpoint_payload(payload: Any) -> Any:
    """Redact credential-bearing keys/strings from checkpoint payloads."""
    return redact_mapping(payload)


def checkpoint_out_dict(node: CheckpointNode) -> dict[str, Any]:
    """Serialize a checkpoint node for API/UI consumption with redaction."""
    return {
        "id": str(node.id),
        "engagement_id": str(node.engagement_id),
        "parent_id": str(node.parent_id) if node.parent_id is not None else None,
        "branch_name": node.branch_name,
        "node_type": node.node_type.value,
        "state_snapshot": redact_checkpoint_snapshot(node.state_snapshot),
        "payload": redact_checkpoint_payload(node.payload),
        "created_at": node.created_at.isoformat() if node.created_at else utc_now_iso(),
    }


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
        "state_snapshot": redact_checkpoint_snapshot(node.state_snapshot),
        "payload": redact_checkpoint_payload(node.payload),
        "token_usage": {
            "input_tokens": int(snapshot.get("branch_input_tokens", 0) or 0),
            "cached_tokens": int(snapshot.get("branch_cached_tokens", 0) or 0),
            "output_tokens": int(snapshot.get("branch_output_tokens", 0) or 0),
            "total_tokens": int(snapshot.get("branch_token_usage", 0) or 0),
        },
        "created_at": created_at.isoformat() if created_at is not None else utc_now_iso(),
    }
