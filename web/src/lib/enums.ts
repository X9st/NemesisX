/** Domain enum unions mirrored from the Control Plane OpenAPI schema. */

export const WORKSPACE_ROLES = [
  'SYSTEM_ADMIN',
  'WORKSPACE_OWNER',
  'REDTEAM_OPERATOR',
  'SECURITY_AUDITOR',
] as const
export type WorkspaceRole = (typeof WORKSPACE_ROLES)[number]

export const SECRET_TYPES = ['LLM_KEY', 'GIT_TOKEN', 'TARGET_AUTH', 'WEBHOOK_SECRET', 'MCP_TOKEN'] as const
export type SecretType = (typeof SECRET_TYPES)[number]

export const ASSET_TYPES = [
  'DOMAIN',
  'IP',
  'CIDR',
  'WEB_APP',
  'API_ENDPOINT',
  'GIT_REPO',
] as const
export type AssetType = (typeof ASSET_TYPES)[number]

export const ASSET_SOURCES = ['MANUAL', 'DISCOVERED', 'EXTERNAL_SYNC', 'SAST_EXTRACTED'] as const
export type AssetSource = (typeof ASSET_SOURCES)[number]

export const ENGAGEMENT_STATUSES = [
  'DRAFT',
  'QUEUED',
  'RUNNING',
  'PAUSED',
  'DEGRADED',
  'COMPLETED',
  'FAILED',
  'CANCELLED',
  'ARCHIVED',
] as const
export type EngagementStatus = (typeof ENGAGEMENT_STATUSES)[number]

export const OPERATION_MODES = ['READ_ONLY', 'ACTIVE_VERIFY'] as const
export type OperationMode = (typeof OPERATION_MODES)[number]

export const CHECKPOINT_NODE_TYPES = [
  'PLAN',
  'TOOL_CALL',
  'SAST_HYPOTHESIS',
  'COMPACTION',
  'HUMAN_INTERVENTION',
  'FINDING_DISCOVERY',
  'PLAN_REVISION',
] as const
export type CheckpointNodeType = (typeof CHECKPOINT_NODE_TYPES)[number]

export const SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'] as const
export type Severity = (typeof SEVERITIES)[number]

export const FINDING_STATUSES = [
  'TRIAGING',
  'CONFIRMED',
  'FALSE_POSITIVE',
  'RISK_ACCEPTED',
  'REMEDIATING',
  'FIXED',
  'REOPENED',
] as const
export type FindingStatus = (typeof FINDING_STATUSES)[number]

export const RETEST_RESULTS = ['STILL_VULNERABLE', 'FIXED', 'INCONCLUSIVE', 'ERROR'] as const
export type RetestResult = (typeof RETEST_RESULTS)[number]

export const PLAYBOOK_FORMATS = ['NEMESIS_YAML', 'PYTHON_ASSERT', 'PLAYWRIGHT_SCRIPT'] as const
export type PlaybookFormat = (typeof PLAYBOOK_FORMATS)[number]

export const RETEST_EXECUTION_MODES = [
  'DETERMINISTIC_PLAYBOOK',
  'AI_ADAPTIVE_FALLBACK',
] as const
export type RetestExecutionMode = (typeof RETEST_EXECUTION_MODES)[number]

export const RUNNER_STATUSES = ['ONLINE', 'OFFLINE', 'DRAINING'] as const
export type RunnerStatus = (typeof RUNNER_STATUSES)[number]

export const LLM_PROVIDERS = ['OPENAI_COMPAT', 'ANTHROPIC', 'GEMINI', 'OLLAMA'] as const
export type LlmProvider = (typeof LLM_PROVIDERS)[number]

export const LLM_TIERS = ['TIER_1_REASONING', 'TIER_2_WORKHORSE', 'TIER_3_FAST'] as const
export type LlmTier = (typeof LLM_TIERS)[number]

export const LLM_HEALTH_STATUSES = ['HEALTHY', 'DEGRADED', 'DISABLED'] as const
export type LlmHealthStatus = (typeof LLM_HEALTH_STATUSES)[number]

export const SKILL_SOURCE_TYPES = ['manual', 'import_md', 'import_zip', 'builtin'] as const
export type SkillSourceType = (typeof SKILL_SOURCE_TYPES)[number]

export const MCP_TRANSPORTS = ['streamable_http', 'sse'] as const
export type McpTransport = (typeof MCP_TRANSPORTS)[number]

export const MCP_SERVER_STATUSES = ['UNKNOWN', 'CONNECTED', 'ERROR'] as const
export type McpServerStatus = (typeof MCP_SERVER_STATUSES)[number]

export const CHANNEL_TYPES = [
  'FEISHU',
  'DINGTALK',
  'WECOM',
  'SLACK',
  'EMAIL',
  'WEBHOOK',
] as const
export type ChannelType = (typeof CHANNEL_TYPES)[number]

export function isEngagementStatus(value: unknown): value is EngagementStatus {
  return typeof value === 'string' && (ENGAGEMENT_STATUSES as readonly string[]).includes(value)
}

export function isCheckpointNodeType(value: unknown): value is CheckpointNodeType {
  return (
    typeof value === 'string' && (CHECKPOINT_NODE_TYPES as readonly string[]).includes(value)
  )
}

export function isSeverity(value: unknown): value is Severity {
  return typeof value === 'string' && (SEVERITIES as readonly string[]).includes(value)
}

export function isOperationMode(value: unknown): value is OperationMode {
  return typeof value === 'string' && (OPERATION_MODES as readonly string[]).includes(value)
}
