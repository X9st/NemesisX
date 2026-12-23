"""Pydantic contracts for Strategist / Operator / Verifier JSON replies."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.domain.enums import Severity

STRATEGIST_CONTRACT = (
    '{"action":"assign","task":"<one concrete subtask>","goal":"<goal>"} | '
    '{"action":"dispatch","summary":"<wave conclusion>","branches":[{"title":"<non-empty>",'
    '"objective":"<concrete objective>"}]} | '
    '{"action":"finalize","summary":"<conclusion or convergence basis>",'
    '"blocked_reason":"<optional>"}'
)
OPERATOR_CONTRACT = (
    '{"tool":"<tool name from available_tools>","arguments":{...},'
    '"rationale":"<short reason>"}'
)
VERIFIER_CONTRACT = (
    '{"confirmed":true|false,"confidence":0.0,"title":"<required if confirmed>",'
    '"vuln_class":"<required if confirmed>","severity":"CRITICAL|HIGH|MEDIUM|LOW|INFO",'
    '"cvss_score":0.0,"description_md":"<required if confirmed>",'
    '"remediation_md":"<required if confirmed>","assertions":{...}}'
)


class StrategistBranch(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    objective: str | None = None
    priority: int | None = None


class StrategistDecision(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    action: Literal["assign", "dispatch", "finalize"]
    task: str | None = None
    goal: str | None = None
    summary: str | None = None
    blocked_reason: str | None = None
    branches: list[StrategistBranch] | None = None

    @field_validator("action", mode="before")
    @classmethod
    def _normalize_action(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("task", "goal", "summary", "blocked_reason")
    @classmethod
    def _clean_optional_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @model_validator(mode="after")
    def _validate_action_fields(self) -> StrategistDecision:
        if self.action == "assign" and not self.task:
            raise ValueError("action=assign requires a non-empty task")
        if self.action == "dispatch":
            if not self.branches:
                raise ValueError("action=dispatch requires a non-empty branches array")
            for index, branch in enumerate(self.branches):
                if not branch.title:
                    raise ValueError(f"branches[{index}].title must be non-empty")
        if self.action == "finalize" and not self.summary:
            raise ValueError("action=finalize requires a non-empty summary")
        return self

    def normalized_payload(self) -> dict[str, Any]:
        data = self.model_dump(exclude_none=True)
        if self.action == "dispatch" and self.branches:
            normalized: list[dict[str, Any]] = []
            for branch in self.branches:
                item: dict[str, Any] = {
                    "title": branch.title,
                    "objective": branch.objective or branch.title,
                }
                if branch.priority is not None:
                    item["priority"] = branch.priority
                normalized.append(item)
            data["branches"] = normalized
        return data


class OperatorChoice(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    tool: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any]
    rationale: str | None = None

    @field_validator("rationale")
    @classmethod
    def _clean_rationale(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    def normalized_payload(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


class VerifierVerdict(BaseModel):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)

    confirmed: bool
    confidence: float = Field(ge=0.0, le=1.0)
    title: str | None = None
    vuln_class: str | None = None
    severity: str | None = None
    cvss_score: float | None = Field(default=None, ge=0.0, le=10.0)
    description_md: str | None = None
    remediation_md: str | None = None
    assertions: dict[str, Any] | None = None
    reason: str | None = None

    @field_validator("severity", mode="before")
    @classmethod
    def _normalize_severity(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper() or None
        return value

    @field_validator("title", "vuln_class", "description_md", "remediation_md", "reason")
    @classmethod
    def _clean_optional_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _validate_verdict(self) -> VerifierVerdict:
        if self.severity is not None:
            allowed = {item.value for item in Severity}
            if self.severity not in allowed:
                raise ValueError(
                    f"severity must be one of {sorted(allowed)}, got {self.severity!r}"
                )
        if self.confirmed:
            missing = [
                field
                for field in (
                    "title",
                    "vuln_class",
                    "severity",
                    "description_md",
                    "remediation_md",
                )
                if not getattr(self, field)
            ]
            if missing:
                raise ValueError(
                    "confirmed=true requires non-empty fields: " + ", ".join(missing)
                )
        return self

    def normalized_payload(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


def format_validation_errors(exc: ValidationError) -> list[str]:
    messages: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ())) or "root"
        messages.append(f"{location}: {error.get('msg', 'invalid value')}")
    return messages or ["invalid output schema"]
