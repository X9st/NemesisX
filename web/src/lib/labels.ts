/**
 * UI copy mappings for backend enum values and technical identifiers.
 *
 * Keep raw enum values in the API/domain layer; every user-facing label goes
 * through the helpers below so the interface never exposes raw uppercase enums.
 */
import type { Tone } from '@/components/ui/Badge'
import type {
  AssetSource,
  AssetType,
  ChannelType,
  LlmHealthStatus,
  LlmProvider,
  LlmTier,
  McpServerStatus,
  McpTransport,
  PlaybookFormat,
  RunnerStatus,
  SecretType,
  SkillSourceType,
} from '@/lib/enums'

export const BRANCH_MAIN_LABEL = '主路径'

export function branchLabel(branch: string | null | undefined): string {
  if (!branch) {
    return '—'
  }
  return branch === 'main' ? BRANCH_MAIN_LABEL : branch
}

// ---------------------------------------------------------------------------
// Operation mode
// ---------------------------------------------------------------------------
export const OPERATION_MODE_LABEL: Record<string, string> = {
  READ_ONLY: '仅信息收集',
  ACTIVE_VERIFY: '允许漏洞验证',
}

export function operationModeLabel(mode: string | null | undefined): string {
  return (mode && OPERATION_MODE_LABEL[mode]) || mode || '—'
}

export function operationModeTone(mode: string | null | undefined): Tone {
  return mode === 'ACTIVE_VERIFY' ? 'warn' : 'info'
}

// ---------------------------------------------------------------------------
// Assets
// ---------------------------------------------------------------------------
export const ASSET_TYPE_LABEL: Record<AssetType, string> = {
  DOMAIN: '域名',
  IP: 'IP 地址',
  CIDR: '网段',
  WEB_APP: 'Web 应用',
  API_ENDPOINT: 'API 接口',
  GIT_REPO: '代码仓库',
}

export function assetTypeLabel(value: string): string {
  return ASSET_TYPE_LABEL[value as AssetType] ?? value
}

export const ASSET_SOURCE_LABEL: Record<AssetSource, string> = {
  MANUAL: '手动录入',
  DISCOVERED: '自动发现',
  EXTERNAL_SYNC: '外部同步',
  SAST_EXTRACTED: '源码提取',
}

export function assetSourceLabel(value: string): string {
  return ASSET_SOURCE_LABEL[value as AssetSource] ?? value
}

// ---------------------------------------------------------------------------
// Secrets & credentials
// ---------------------------------------------------------------------------
export const SECRET_TYPE_LABEL: Record<SecretType, string> = {
  LLM_KEY: '模型 API 密钥',
  GIT_TOKEN: '代码仓库访问令牌',
  TARGET_AUTH: '目标系统凭证',
  WEBHOOK_SECRET: '通知签名密钥',
  MCP_TOKEN: 'MCP 服务 Token',
}

export function secretTypeLabel(value: string): string {
  return SECRET_TYPE_LABEL[value as SecretType] ?? value
}

// ---------------------------------------------------------------------------
// LLM routing pool
// ---------------------------------------------------------------------------
export const LLM_PROVIDER_LABEL: Record<LlmProvider, string> = {
  OPENAI_COMPAT: 'OpenAI 兼容接口',
  ANTHROPIC: 'Anthropic',
  GEMINI: 'Google Gemini',
  OLLAMA: 'Ollama（本地模型）',
}

export function llmProviderLabel(value: string): string {
  return LLM_PROVIDER_LABEL[value as LlmProvider] ?? value
}

export const LLM_TIER_LABEL: Record<LlmTier, string> = {
  TIER_1_REASONING: '第一层 · 深度推理',
  TIER_2_WORKHORSE: '第二层 · 主力执行',
  TIER_3_FAST: '第三层 · 快速响应',
}

export function llmTierLabel(value: string): string {
  return LLM_TIER_LABEL[value as LlmTier] ?? value
}

export const LLM_HEALTH_LABEL: Record<LlmHealthStatus, string> = {
  HEALTHY: '运行正常',
  DEGRADED: '响应异常 · 已降级',
  DISABLED: '已停用',
}

export const LLM_HEALTH_TONE: Record<LlmHealthStatus, Tone> = {
  HEALTHY: 'ok',
  DEGRADED: 'warn',
  DISABLED: 'neutral',
}

export function llmHealthLabel(value: string): string {
  return LLM_HEALTH_LABEL[value as LlmHealthStatus] ?? value
}

export function llmHealthTone(value: string): Tone {
  return LLM_HEALTH_TONE[value as LlmHealthStatus] ?? 'neutral'
}

// ---------------------------------------------------------------------------
// Skills & external tools
// ---------------------------------------------------------------------------
export const SKILL_SOURCE_LABEL: Record<SkillSourceType, string> = {
  manual: '手动创建',
  import_md: 'Markdown 导入',
  import_zip: '技能包导入',
  builtin: '系统预置',
}

export function skillSourceLabel(value: string): string {
  return SKILL_SOURCE_LABEL[value as SkillSourceType] ?? value
}

export const MCP_TRANSPORT_LABEL: Record<McpTransport, string> = {
  streamable_http: 'Streamable HTTP',
  sse: 'SSE',
}

export function mcpTransportLabel(value: string): string {
  return MCP_TRANSPORT_LABEL[value as McpTransport] ?? value
}

export const MCP_STATUS_LABEL: Record<McpServerStatus, string> = {
  UNKNOWN: '待同步',
  CONNECTED: '连接正常',
  ERROR: '连接异常',
}

export const MCP_STATUS_TONE: Record<McpServerStatus, Tone> = {
  UNKNOWN: 'neutral',
  CONNECTED: 'ok',
  ERROR: 'danger',
}

export function mcpStatusLabel(value: string): string {
  return MCP_STATUS_LABEL[value as McpServerStatus] ?? value
}

export function mcpStatusTone(value: string): Tone {
  return MCP_STATUS_TONE[value as McpServerStatus] ?? 'neutral'
}

// ---------------------------------------------------------------------------
// Notification channels
// ---------------------------------------------------------------------------
export const CHANNEL_LABEL: Record<ChannelType, string> = {
  FEISHU: '飞书',
  DINGTALK: '钉钉',
  WECOM: '企业微信',
  SLACK: 'Slack',
  EMAIL: '邮件（SMTP）',
  WEBHOOK: '通用 Webhook',
}

export function channelTypeLabel(value: string): string {
  return CHANNEL_LABEL[value as ChannelType] ?? value
}

const PROVIDER_DELIVERY_LABEL: Record<string, string> = {
  feishu: '飞书',
  dingtalk: '钉钉',
  wecom: '企业微信',
  slack: 'Slack',
  email: '邮件',
  webhook: 'Webhook',
}

export function deliveryProviderLabel(value: string): string {
  return PROVIDER_DELIVERY_LABEL[value.toLowerCase()] ?? value
}

// ---------------------------------------------------------------------------
// Scan nodes (runner nodes)
// ---------------------------------------------------------------------------
export const RUNNER_STATUS_LABEL: Record<RunnerStatus, string> = {
  ONLINE: '在线',
  OFFLINE: '离线',
  DRAINING: '排空中',
}

export const RUNNER_STATUS_TONE: Record<RunnerStatus, Tone> = {
  ONLINE: 'ok',
  OFFLINE: 'neutral',
  DRAINING: 'warn',
}

export function runnerStatusLabel(value: string): string {
  return RUNNER_STATUS_LABEL[value as RunnerStatus] ?? value
}

export function runnerStatusTone(value: string): Tone {
  return RUNNER_STATUS_TONE[value as RunnerStatus] ?? 'neutral'
}

// ---------------------------------------------------------------------------
// Playbooks (PoC verification scripts)
// ---------------------------------------------------------------------------
export const PLAYBOOK_FORMAT_LABEL: Record<PlaybookFormat, string> = {
  NEMESIS_YAML: 'NemesisX YAML',
  PYTHON_ASSERT: 'Python 断言脚本',
  PLAYWRIGHT_SCRIPT: 'Playwright 浏览器脚本',
}

export function playbookFormatLabel(value: string): string {
  return PLAYBOOK_FORMAT_LABEL[value as PlaybookFormat] ?? value
}

// ---------------------------------------------------------------------------
// Block / terminal / alert reason copy
// ---------------------------------------------------------------------------
export const BLOCK_REASON_LABEL: Record<string, string> = {
  OUT_OF_SCOPE: '超出授权范围',
  READ_ONLY_BLOCKED: '仅信息收集模式已拦截',
  DESTRUCTIVE_BLOCKED: '破坏性操作已拦截',
  CIRCUIT_OPEN: '目标异常熔断',
  RATE_LIMITED: '请求过于频繁',
  NO_POLICY: '尚未同步授权策略',
}

export function blockReasonLabel(reason: string | null | undefined): string {
  if (!reason) {
    return ''
  }
  return BLOCK_REASON_LABEL[reason] ?? reason
}

export const TERMINAL_REASON_LABEL: Record<string, string> = {
  STALLED: '检测到重复动作，已暂停',
  TOKEN_BUDGET_EXCEEDED: 'Token 预算已用尽',
  MAX_STEPS_EXCEEDED: '达到最大步数',
  USER_PAUSED: '用户已暂停',
  USER_CANCELLED: '用户已终止',
  LLM_UNAVAILABLE: '模型服务暂不可用',
  INVALID_AGENT_OUTPUT: '智能体输出异常',
  ENGINE_ERROR: '任务引擎异常',
}

export function terminalReasonLabel(reason: string | null | undefined): string {
  if (!reason) {
    return ''
  }
  return TERMINAL_REASON_LABEL[reason] ?? reason
}

export const GATEWAY_ALERT_LABEL: Record<string, string> = {
  GATEWAY_ALERT_TYPE_WAF_DETECTED: 'WAF 防护告警',
  GATEWAY_ALERT_TYPE_TARGET_DEGRADED: '目标异常熔断',
  GATEWAY_ALERT_TYPE_SCOPE_BLOCKED: '越界访问拦截',
  GATEWAY_ALERT_TYPE_READ_ONLY_BLOCKED: '仅信息收集模式拦截',
  GATEWAY_ALERT_TYPE_UNSPECIFIED: '安全护栏提示',
  WAF_DETECTED: 'WAF 防护告警',
  TARGET_DEGRADED: '目标异常熔断',
  SCOPE_BLOCKED: '越界访问拦截',
  READ_ONLY_BLOCKED: '仅信息收集模式拦截',
  UNSPECIFIED: '安全护栏提示',
  UNKNOWN: '安全护栏告警',
}

export function gatewayAlertLabel(alertType: string | null | undefined): string {
  if (!alertType) {
    return '安全护栏告警'
  }
  return GATEWAY_ALERT_LABEL[alertType] ?? alertType
}

// ---------------------------------------------------------------------------
// Audit logs
// ---------------------------------------------------------------------------
const AUDIT_ACTION_LABEL: Record<string, string> = {
  'auth.register': '注册账号',
  'auth.login': '登录',
  'workspace.created': '创建工作空间',
  'workspace.updated': '更新工作空间',
  'workspace.deleted': '删除工作空间',
  'workspace.member.added': '添加成员',
  'workspace.member.role_changed': '调整成员角色',
  'workspace.member.removed': '移除成员',
  'member.added': '添加成员',
  'member.role.updated': '调整成员角色',
  'member.removed': '移除成员',
  'vault.secret.created': '新增凭证',
  'vault.secret.revealed': '查看凭证明文',
  'vault.secret.deleted': '删除凭证',
  'secret.created': '新增凭证',
  'secret.revealed': '查看凭证明文',
  'secret.deleted': '删除凭证',
  'asset.created': '新增资产',
  'asset.updated': '更新资产',
  'engagement.created': '创建渗透任务',
  'engagement.updated': '更新渗透任务',
  'engagement.control.start': '启动渗透任务',
  'engagement.control.pause': '暂停渗透任务',
  'engagement.control.resume': '继续渗透任务',
  'engagement.control.cancel': '终止渗透任务',
  'engagement.replay.http': '手动重放请求',
  'engagement.branch.forked': '新建探索分支',
  'engagement.archive.exported': '导出任务包',
  'archive.restored': '导入任务包',
  'finding.status.changed': '更新漏洞状态',
  'finding.retest.executed': '执行漏洞复测',
  'playbook.updated': '修改复测脚本',
  'runner.token.created': '签发节点接入密钥',
  'llm_endpoint.created': '添加模型端点',
  'llm_endpoint.updated': '更新模型端点',
  'llm_endpoint.deleted': '删除模型端点',
  'notification_channel.created': '创建通知渠道',
  'notification_channel.updated': '更新通知渠道',
  'notification_channel.deleted': '删除通知渠道',
  'notification_channel.tested': '测试通知渠道',
}

export function auditActionLabel(action: string): string {
  return AUDIT_ACTION_LABEL[action] ?? action
}

const AUDIT_RESOURCE_LABEL: Record<string, string> = {
  workspace: '工作空间',
  member: '成员',
  secret: '凭证',
  asset: '资产',
  engagement: '渗透任务',
  checkpoint_node: '检查点',
  finding: '漏洞',
  playbook: '复测脚本',
  runner_bootstrap_token: '节点接入密钥',
  llm_endpoint: '模型端点',
  notification_channel: '通知渠道',
  user: '用户',
}

export function auditResourceLabel(resourceType: string): string {
  return AUDIT_RESOURCE_LABEL[resourceType] ?? resourceType
}


// ---------------------------------------------------------------------------
// Vulnerability classes (best-effort mapping, unknown values fall back raw)
// ---------------------------------------------------------------------------
const VULN_CLASS_LABEL: Record<string, string> = {
  SQLI: 'SQL 注入',
  SQL_INJECTION: 'SQL 注入',
  IDOR: '越权访问（IDOR）',
  XSS: '跨站脚本（XSS）',
  SSRF: '服务端请求伪造（SSRF）',
  AUTH_BYPASS: '认证绕过',
  RCE: '远程命令执行（RCE）',
  COMMAND_INJECTION: '命令注入',
  PATH_TRAVERSAL: '路径穿越',
  CSRF: '跨站请求伪造（CSRF）',
  INFO_DISCLOSURE: '信息泄露',
  OPEN_REDIRECT: '开放重定向',
  UNCLASSIFIED: '未分类',
  UNKNOWN: '未分类',
}

export function vulnClassLabel(value: string | null | undefined): string {
  if (!value) {
    return '未分类'
  }
  const key = value.trim().toUpperCase()
  return VULN_CLASS_LABEL[key] ?? value
}
