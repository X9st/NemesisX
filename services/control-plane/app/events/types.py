"""Event envelope and event-type constants for the Milestone 4 event stream."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

EVENT_CHECKPOINT_CREATED = "checkpoint.created"
EVENT_TRAFFIC_TELEMETRY = "traffic.telemetry"
EVENT_TOOL_OUTPUT_CHUNK = "tool.output.chunk"
EVENT_FINDING_DISCOVERED = "finding.discovered"
EVENT_FINDING_CONFIRMED = "finding.confirmed"
EVENT_GATEWAY_ALERT = "gateway.alert"
EVENT_ENGAGEMENT_STATUS = "engagement.status"

EVENT_TYPES: tuple[str, ...] = (
    EVENT_CHECKPOINT_CREATED,
    EVENT_TRAFFIC_TELEMETRY,
    EVENT_TOOL_OUTPUT_CHUNK,
    EVENT_FINDING_DISCOVERED,
    EVENT_FINDING_CONFIRMED,
    EVENT_GATEWAY_ALERT,
    EVENT_ENGAGEMENT_STATUS,
)


def utc_now_iso() -> str:
    """Return the current time as an ISO-8601 UTC string."""
    return datetime.now(UTC).isoformat()


@dataclass(slots=True)
class Event:
    """One event delivered over SSE / published on the event bus."""

    id: str
    type: str
    engagement_id: str
    timestamp: str
    data: dict[str, Any]
    workspace_id: str | None = None

    def to_envelope(self) -> dict[str, Any]:
        """Serialize to the SSE JSON payload shape."""
        body: dict[str, Any] = {
            "id": self.id,
            "type": self.type,
            "engagement_id": self.engagement_id,
            "timestamp": self.timestamp,
            "data": self.data,
        }
        if self.workspace_id is not None:
            body["workspace_id"] = self.workspace_id
        return body

    def to_bytes(self) -> bytes:
        return json.dumps(
            {
                "type": self.type,
                "engagement_id": self.engagement_id,
                "workspace_id": self.workspace_id,
                "timestamp": self.timestamp,
                "data": self.data,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")

    @classmethod
    def from_bytes(cls, raw: bytes, *, event_id: str) -> Event:
        """Rebuild an event from a bus payload; raises ValueError when malformed."""
        parsed: Any = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("event payload must be a JSON object")
        event_type = parsed.get("type")
        engagement_id = parsed.get("engagement_id")
        data = parsed.get("data")
        if not isinstance(event_type, str) or not isinstance(engagement_id, str):
            raise ValueError("event payload is missing type/engagement_id")
        if not isinstance(data, dict):
            data = {}
        workspace_id = parsed.get("workspace_id")
        return cls(
            id=event_id,
            type=event_type,
            engagement_id=engagement_id,
            timestamp=str(parsed.get("timestamp") or utc_now_iso()),
            data=data,
            workspace_id=str(workspace_id) if isinstance(workspace_id, str) else None,
        )

    def to_sse(self) -> str:
        """Render one Server-Sent-Events frame (terminated by a blank line)."""
        payload = json.dumps(
            self.to_envelope(), ensure_ascii=False, separators=(",", ":"), default=str
        )
        return f"id: {self.id}\nevent: {self.type}\ndata: {payload}\n\n"
