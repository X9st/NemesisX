import type { CheckpointOut, EngagementOut, FindingOut, UserOut, WorkspaceOut } from '@/api/types'
import { useAuthStore } from '@/stores/authStore'

export function makeUser(overrides: Partial<UserOut> = {}): UserOut {
  return {
    id: 'user-1',
    email: 'operator@example.com',
    display_name: '红队操作员',
    is_system_admin: false,
    is_active: true,
    created_at: '2025-01-01T00:00:00Z',
    last_login_at: null,
    ...overrides,
  }
}

export function makeWorkspace(overrides: Partial<WorkspaceOut> = {}): WorkspaceOut {
  return {
    id: 'ws-1',
    slug: 'default',
    name: '默认工作空间',
    quota_config: {},
    role: 'WORKSPACE_OWNER',
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
    ...overrides,
  }
}

export function setAuthRole(
  role: WorkspaceOut['role'],
  options: { systemAdmin?: boolean; workspaceId?: string } = {},
): void {
  const workspace = makeWorkspace({ id: options.workspaceId ?? 'ws-1', role })
  useAuthStore.setState({
    token: 'test-token',
    user: makeUser({ is_system_admin: options.systemAdmin ?? false }),
    currentWorkspaceId: workspace.id,
    workspaces: [workspace],
  })
}

export function makeEngagement(overrides: Partial<EngagementOut> = {}): EngagementOut {
  return {
    id: 'eng-1',
    workspace_id: 'ws-1',
    name: 'example.com 灰盒评估',
    description: null,
    status: 'DRAFT',
    operation_mode: 'READ_ONLY',
    runner_selector: {},
    source_code_ref: null,
    safety_policy: {},
    terminal_reason: null,
    token_usage: {},
    skill_ids: [],
    mcp_server_ids: [],
    custom_tool_ids: [],
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
    ...overrides,
  }
}

export function makeCheckpoint(overrides: Partial<CheckpointOut> = {}): CheckpointOut {
  return {
    id: 'cp-1',
    engagement_id: 'eng-1',
    parent_id: null,
    branch_name: 'main',
    node_type: 'PLAN',
    state_snapshot: {},
    payload: {},
    created_at: '2025-01-01T00:00:00Z',
    ...overrides,
  }
}

export function makeFinding(overrides: Partial<FindingOut> = {}): FindingOut {
  return {
    id: 'finding-1',
    workspace_id: 'ws-1',
    engagement_id: 'eng-1',
    asset_id: 'asset-1',
    checkpoint_node_id: null,
    fingerprint: 'fp-1',
    title: '订单查询接口存在 SQL 注入',
    vuln_class: 'SQLI',
    severity: 'HIGH',
    cvss_score: 8.1,
    status: 'TRIAGING',
    description_md: '## 概述\n\n参数 `id` 未使用预编译语句。',
    remediation_md: '- 使用参数化查询',
    report_md: null,
    evidence_request: null,
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
    ...overrides,
  }
}
