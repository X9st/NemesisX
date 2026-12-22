"""Pydantic schemas for engagement goals, constraints and operator scope rules."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import (
    ConstraintCategory,
    ConstraintEffect,
    GoalStatus,
    ScopeMatchType,
    ScopeRuleEffect,
    ScopeRuleSource,
)


class _ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _clean_text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _blank_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


class EngagementGoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    vuln_class: str | None = Field(default=None, max_length=80)
    status: GoalStatus = GoalStatus.PENDING
    evidence_summary: str | None = Field(default=None, max_length=4000)

    @field_validator("title", mode="before")
    @classmethod
    def _trim_title(cls, value: object) -> object:
        return _clean_text(value)

    @field_validator("vuln_class", "evidence_summary", mode="before")
    @classmethod
    def _blank_none(cls, value: object) -> object:
        return _blank_to_none(_clean_text(value))


class EngagementGoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    vuln_class: str | None = Field(default=None, max_length=80)
    status: GoalStatus | None = None
    evidence_summary: str | None = Field(default=None, max_length=4000)

    @field_validator("title", mode="before")
    @classmethod
    def _trim_title(cls, value: object) -> object:
        return _clean_text(value) if value is not None else None

    @field_validator("vuln_class", "evidence_summary", mode="before")
    @classmethod
    def _blank_none(cls, value: object) -> object:
        if value is None:
            return None
        return _blank_to_none(_clean_text(value))


class EngagementGoalOut(_ORMModel):
    id: uuid.UUID
    engagement_id: uuid.UUID
    title: str
    vuln_class: str | None
    status: GoalStatus
    evidence_summary: str | None
    created_at: datetime
    updated_at: datetime


class EngagementConstraintCreate(BaseModel):
    effect: ConstraintEffect = ConstraintEffect.ALLOW
    category: ConstraintCategory = ConstraintCategory.GENERAL
    content: str = Field(min_length=1, max_length=4000)
    enabled: bool = True

    @field_validator("content", mode="before")
    @classmethod
    def _trim_content(cls, value: object) -> object:
        return _clean_text(value)


class EngagementConstraintUpdate(BaseModel):
    effect: ConstraintEffect | None = None
    category: ConstraintCategory | None = None
    content: str | None = Field(default=None, min_length=1, max_length=4000)
    enabled: bool | None = None

    @field_validator("content", mode="before")
    @classmethod
    def _trim_content(cls, value: object) -> object:
        return _clean_text(value) if value is not None else None


class EngagementConstraintOut(_ORMModel):
    id: uuid.UUID
    engagement_id: uuid.UUID
    effect: ConstraintEffect
    category: ConstraintCategory
    content: str
    enabled: bool
    created_at: datetime
    updated_at: datetime


class EngagementScopeRuleCreate(BaseModel):
    effect: ScopeRuleEffect = ScopeRuleEffect.ALLOW
    match_type: ScopeMatchType = ScopeMatchType.DOMAIN_WILDCARD
    pattern: str = Field(min_length=1, max_length=1000)
    priority: int = Field(default=10, ge=0, le=10_000)

    @field_validator("pattern", mode="before")
    @classmethod
    def _trim_pattern(cls, value: object) -> object:
        return _clean_text(value)


class EngagementScopeRuleUpdate(BaseModel):
    effect: ScopeRuleEffect | None = None
    match_type: ScopeMatchType | None = None
    pattern: str | None = Field(default=None, min_length=1, max_length=1000)
    priority: int | None = Field(default=None, ge=0, le=10_000)

    @field_validator("pattern", mode="before")
    @classmethod
    def _trim_pattern(cls, value: object) -> object:
        return _clean_text(value) if value is not None else None


class EngagementScopeRuleOut(_ORMModel):
    id: uuid.UUID
    engagement_id: uuid.UUID
    effect: ScopeRuleEffect
    match_type: ScopeMatchType
    pattern: str
    priority: int
    source: ScopeRuleSource = ScopeRuleSource.MANUAL
    created_at: datetime
    updated_at: datetime
