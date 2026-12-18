"""Pydantic contracts for SAST extraction results (docs/03 §7.3)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

HypothesisCategory = Literal[
    "MISSING_AUTH",
    "SQLI_SINK",
    "SSRF_SINK",
    "CMD_EXEC",
    "DESERIALIZATION",
    "HIDDEN_ROUTE",
]
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW"]


class SASTRoute(BaseModel):
    """One extracted HTTP route (static + method + auth posture)."""

    framework: str
    http_method: str
    route_path: str
    handler: str
    requires_auth: bool = False
    file_path: str
    start_line: int
    end_line: int


class SASTHypothesis(BaseModel):
    """Candidate vulnerability hypothesis injected into the DAG."""

    hypothesis_id: str
    category: HypothesisCategory
    confidence: ConfidenceLevel
    http_method: str | None = None
    route_path: str | None = None
    file_path: str
    start_line: int
    end_line: int
    code_snippet: str
    verification_hint: str


class SASTScanResult(BaseModel):
    """Aggregate output of one repository scan."""

    root: str
    files_scanned: int = 0
    files_skipped: int = 0
    timed_out: bool = False
    routes: list[SASTRoute] = Field(default_factory=list)
    hypotheses: list[SASTHypothesis] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)
