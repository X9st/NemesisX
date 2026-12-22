"""Import every ORM model so ``Base.metadata`` is complete."""

from __future__ import annotations

from app.domain.models.asset import Asset, ScopeRule
from app.domain.models.audit import AuditLog
from app.domain.models.base import Base
from app.domain.models.engagement import (
    CheckpointNode,
    Engagement,
    EngagementAttachment,
    SideQuestion,
)
from app.domain.models.exploration import ExplorationBranch
from app.domain.models.extensions import (
    BuiltinToolOverride,
    CustomTool,
    McpServer,
    Skill,
)
from app.domain.models.finding import (
    EvidenceCapsule,
    Finding,
    Playbook,
    RetestRun,
)
from app.domain.models.identity import (
    SecretVault,
    SystemSetting,
    User,
    Workspace,
    WorkspaceMember,
)
from app.domain.models.infra import (
    LlmEndpoint,
    LlmInvocationLog,
    NotificationChannel,
    NotificationRule,
    RunnerBootstrapToken,
    RunnerNode,
)
from app.domain.models.memory import ExperienceMemory
from app.domain.models.planning import EngagementConstraint, EngagementGoal
from app.domain.models.request_fingerprint import EngagementRequestFingerprint

__all__ = [
    "Asset",
    "AuditLog",
    "Base",
    "BuiltinToolOverride",
    "CheckpointNode",
    "CustomTool",
    "Engagement",
    "EngagementAttachment",
    "EngagementConstraint",
    "EngagementGoal",
    "EngagementRequestFingerprint",
    "EvidenceCapsule",
    "ExperienceMemory",
    "ExplorationBranch",
    "Finding",
    "LlmEndpoint",
    "LlmInvocationLog",
    "McpServer",
    "NotificationChannel",
    "NotificationRule",
    "Playbook",
    "RetestRun",
    "RunnerBootstrapToken",
    "RunnerNode",
    "ScopeRule",
    "SecretVault",
    "SideQuestion",
    "Skill",
    "SystemSetting",
    "User",
    "Workspace",
    "WorkspaceMember",
]
