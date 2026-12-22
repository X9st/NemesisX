"""Domain enumerations shared by ORM models, schemas and services."""

from __future__ import annotations

from enum import StrEnum


class WorkspaceRole(StrEnum):
    SYSTEM_ADMIN = "SYSTEM_ADMIN"
    WORKSPACE_OWNER = "WORKSPACE_OWNER"
    REDTEAM_OPERATOR = "REDTEAM_OPERATOR"
    SECURITY_AUDITOR = "SECURITY_AUDITOR"


class SecretType(StrEnum):
    LLM_KEY = "LLM_KEY"
    GIT_TOKEN = "GIT_TOKEN"
    TARGET_AUTH = "TARGET_AUTH"
    WEBHOOK_SECRET = "WEBHOOK_SECRET"
    MCP_TOKEN = "MCP_TOKEN"


class AssetType(StrEnum):
    DOMAIN = "DOMAIN"
    IP = "IP"
    CIDR = "CIDR"
    WEB_APP = "WEB_APP"
    API_ENDPOINT = "API_ENDPOINT"
    GIT_REPO = "GIT_REPO"


class AssetDimension(StrEnum):
    ROOT_DOMAIN = "root_domain"
    SUBDOMAIN = "subdomain"
    IP = "ip"
    APP = "app"
    SERVICE = "service"
    API = "api"


class AssetSource(StrEnum):
    MANUAL = "MANUAL"
    DISCOVERED = "DISCOVERED"
    EXTERNAL_SYNC = "EXTERNAL_SYNC"
    SAST_EXTRACTED = "SAST_EXTRACTED"


class ScopeRuleEffect(StrEnum):
    ALLOW = "ALLOW"
    DENY = "DENY"


class ScopeMatchType(StrEnum):
    CIDR = "CIDR"
    DOMAIN_WILDCARD = "DOMAIN_WILDCARD"
    URL_REGEX = "URL_REGEX"
    PORT_RANGE = "PORT_RANGE"


class ScopeRuleSource(StrEnum):
    MANUAL = "MANUAL"
    DERIVED = "DERIVED"
    AUTO = "AUTO"


class EngagementStatus(StrEnum):
    DRAFT = "DRAFT"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    DEGRADED = "DEGRADED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    ARCHIVED = "ARCHIVED"


class OperationMode(StrEnum):
    READ_ONLY = "READ_ONLY"
    ACTIVE_VERIFY = "ACTIVE_VERIFY"


class CheckpointNodeType(StrEnum):
    PLAN = "PLAN"
    TOOL_CALL = "TOOL_CALL"
    SAST_HYPOTHESIS = "SAST_HYPOTHESIS"
    COMPACTION = "COMPACTION"
    HUMAN_INTERVENTION = "HUMAN_INTERVENTION"
    FINDING_DISCOVERY = "FINDING_DISCOVERY"
    PLAN_REVISION = "PLAN_REVISION"


class ExplorationBranchSource(StrEnum):
    AUTO = "AUTO"
    HUMAN = "HUMAN"


class ExplorationBranchStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    PAUSED = "PAUSED"
    CANCELLED = "CANCELLED"


class GoalStatus(StrEnum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    ACHIEVED = "ACHIEVED"
    BLOCKED = "BLOCKED"


class ConstraintEffect(StrEnum):
    ALLOW = "ALLOW"
    DENY = "DENY"


class ConstraintCategory(StrEnum):
    SCOPE = "scope"
    VULN_RULE = "vuln_rule"
    QUOTA = "quota"
    AUTH = "auth"
    GENERAL = "general"


class Severity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class FindingStatus(StrEnum):
    TRIAGING = "TRIAGING"
    CONFIRMED = "CONFIRMED"
    FALSE_POSITIVE = "FALSE_POSITIVE"
    RISK_ACCEPTED = "RISK_ACCEPTED"
    REMEDIATING = "REMEDIATING"
    FIXED = "FIXED"
    REOPENED = "REOPENED"


class EvidenceCapsuleType(StrEnum):
    HTTP_TRAFFIC = "HTTP_TRAFFIC"
    BROWSER_SCREENSHOT = "BROWSER_SCREENSHOT"
    COMMAND_OUTPUT = "COMMAND_OUTPUT"
    SAST_TRACE = "SAST_TRACE"


class PlaybookFormat(StrEnum):
    NEMESIS_YAML = "NEMESIS_YAML"
    PYTHON_ASSERT = "PYTHON_ASSERT"
    PLAYWRIGHT_SCRIPT = "PLAYWRIGHT_SCRIPT"


class RetestExecutionMode(StrEnum):
    DETERMINISTIC_PLAYBOOK = "DETERMINISTIC_PLAYBOOK"
    AI_ADAPTIVE_FALLBACK = "AI_ADAPTIVE_FALLBACK"


class RetestResult(StrEnum):
    STILL_VULNERABLE = "STILL_VULNERABLE"
    FIXED = "FIXED"
    INCONCLUSIVE = "INCONCLUSIVE"
    ERROR = "ERROR"


class RunnerStatus(StrEnum):
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    DRAINING = "DRAINING"


class LlmProvider(StrEnum):
    OPENAI_COMPAT = "OPENAI_COMPAT"
    ANTHROPIC = "ANTHROPIC"
    GEMINI = "GEMINI"
    OLLAMA = "OLLAMA"


class LlmTier(StrEnum):
    TIER_1_REASONING = "TIER_1_REASONING"
    TIER_2_WORKHORSE = "TIER_2_WORKHORSE"
    TIER_3_FAST = "TIER_3_FAST"


class LlmHealthStatus(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    DISABLED = "DISABLED"


class LlmInvocationRole(StrEnum):
    STRATEGIST = "STRATEGIST"
    OPERATOR = "OPERATOR"
    VERIFIER = "VERIFIER"
    COMPACTOR = "COMPACTOR"
    SIDE_QUESTION = "SIDE_QUESTION"


class LlmInvocationStatus(StrEnum):
    SUCCESS = "SUCCESS"
    RATE_LIMITED = "RATE_LIMITED"
    ERROR = "ERROR"


class NotificationChannelType(StrEnum):
    FEISHU = "FEISHU"
    DINGTALK = "DINGTALK"
    WECOM = "WECOM"
    SLACK = "SLACK"
    EMAIL = "EMAIL"
    WEBHOOK = "WEBHOOK"


class SkillSourceType(StrEnum):
    MANUAL = "manual"
    IMPORT_MD = "import_md"
    IMPORT_ZIP = "import_zip"
    BUILTIN = "builtin"


class McpTransport(StrEnum):
    SSE = "sse"
    STREAMABLE_HTTP = "streamable_http"


class McpServerStatus(StrEnum):
    UNKNOWN = "UNKNOWN"
    CONNECTED = "CONNECTED"
    ERROR = "ERROR"
