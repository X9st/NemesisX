import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  getEngagement: vi.fn(),
  listCheckpoints: vi.fn(),
  listExplorationBranches: vi.fn(),
  skipExplorationBranch: vi.fn(),
  submitIntervention: vi.fn(),
  uploadEngagementAttachment: vi.fn(),
  controlEngagement: vi.fn(),
  downloadEngagementArchive: vi.fn(),
  updateEngagement: vi.fn(),
  forkCheckpoint: vi.fn(),
  replayRequest: vi.fn(),
  listSideQuestions: vi.fn(),
  createSideQuestion: vi.fn(),
}))
const findingsApi = vi.hoisted(() => ({ listFindings: vi.fn() }))
const assetsApi = vi.hoisted(() => ({ queryAssets: vi.fn() }))
const settingsApi = vi.hoisted(() => ({ listLlmEndpoints: vi.fn() }))
const extensionsApi = vi.hoisted(() => ({
  listSkills: vi.fn(),
  listMcpServers: vi.fn(),
  listCustomTools: vi.fn(),
}))
const runnersApi = vi.hoisted(() => ({ listRunners: vi.fn() }))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/engagements', () => api)
vi.mock('@/api/findings', () => findingsApi)
vi.mock('@/api/assets', () => assetsApi)
vi.mock('@/api/settings', () => settingsApi)
vi.mock('@/api/extensions', () => extensionsApi)
vi.mock('@/api/runners', () => runnersApi)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@/hooks/useEventStream', () => ({ useEventStream: () => 'live' as const }))
vi.mock('@/components/MonacoEditor', () => ({ MonacoEditor: () => null }))
vi.mock('@/features/workbench/components/TopologyCanvas', () => ({
  TopologyCanvas: ({
    checkpoints,
    branches,
  }: {
    checkpoints: unknown[]
    branches?: unknown[]
  }) => (
    <div data-testid="attack-graph">
      节点 {checkpoints.length} · 分支 {branches?.length ?? 0}
    </div>
  ),
}))
vi.mock('allotment', async () => {
  const { createElement } = await import('react')
  const Allotment = Object.assign(
    ({ children }: { children?: import('react').ReactNode }) =>
      createElement('div', null, children),
    {
      Pane: ({ children }: { children?: import('react').ReactNode }) =>
        createElement('div', null, children),
    },
  )
  return { Allotment }
})
vi.mock('@tanstack/react-router', async () => {
  const { createElement } = await import('react')
  return {
    Link: ({
      children,
      className,
      'aria-label': ariaLabel,
    }: {
      children?: import('react').ReactNode
      className?: string
      'aria-label'?: string
    }) => createElement('a', { href: '#', className, 'aria-label': ariaLabel }, children),
    useParams: () => ({ eid: 'eng-1' }),
  }
})

import { WorkbenchPage } from '@/features/workbench/WorkbenchPage'
import { useEventStore } from '@/stores/eventStore'
import { useLayoutStore } from '@/stores/layoutStore'
import {
  makeCheckpoint,
  makeEngagement,
  makeFinding,
  setAuthRole,
} from '@/test/fixtures'

const engagement = makeEngagement({
  id: 'eng-1',
  workspace_id: 'ws-1',
  name: '订单系统评估',
  status: 'RUNNING',
  finding_counts: { critical: 0, high: 1, medium: 0, low: 0 },
})

const plan = makeCheckpoint({
  id: 'cp-plan',
  node_type: 'PLAN',
  branch_name: 'main',
  created_at: '2025-01-01T00:00:01Z',
  state_snapshot: { active_goals: ['排查订单接口越权'], step_count: 3 },
})
const findingNode = makeCheckpoint({
  id: 'cp-finding',
  parent_id: 'cp-plan',
  node_type: 'FINDING_DISCOVERY',
  branch_name: 'main',
  created_at: '2025-01-01T00:00:02Z',
  payload: { finding_id: 'f-1', title: '订单 SQL 注入', severity: 'HIGH' },
})
const finding = makeFinding({
  id: 'f-1',
  engagement_id: 'eng-1',
  asset_id: 'asset-1',
  checkpoint_node_id: 'cp-finding',
  severity: 'HIGH',
  title: '订单 SQL 注入',
})
const asset = {
  id: 'asset-1',
  workspace_id: 'ws-1',
  asset_type: 'WEB_APP' as const,
  identifier: 'https://target.example',
  normalized_host: 'target.example',
  port: null,
  tech_stack: [],
  tags: [],
  custom_attrs: {},
  source: 'DISCOVERED' as const,
  external_ref_id: null,
  risk_score: 0,
  last_seen_at: null,
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <WorkbenchPage />
    </QueryClientProvider>,
  )
}

let serverCheckpoints = [plan, findingNode]

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  serverCheckpoints = [plan, findingNode]
  useLayoutStore.setState({
    theme: 'dark',
    sidebarCollapsed: false,
    outlineCollapsed: false,
    workbenchViewMode: 'conversation',
  })
  useEventStore.setState({
    engagementId: 'eng-1',
    lastEventId: null,
    connection: 'live',
    checkpoints: [],
    traffic: [],
    terminal: [],
    alerts: [],
    findings: [],
    statusEvent: null,
  })
  api.getEngagement.mockResolvedValue(engagement)
  api.listCheckpoints.mockImplementation(async () => serverCheckpoints)
  api.listExplorationBranches.mockResolvedValue([])
  extensionsApi.listSkills.mockResolvedValue([])
  extensionsApi.listMcpServers.mockResolvedValue([])
  extensionsApi.listCustomTools.mockResolvedValue([])
  runnersApi.listRunners.mockResolvedValue([])
  findingsApi.listFindings.mockResolvedValue([finding])
  assetsApi.queryAssets.mockResolvedValue({
    items: [asset],
    aggregates: { total: 1, by_type: { WEB_APP: 1 }, by_source: { DISCOVERED: 1 }, max_risk: 0, avg_risk: 0 },
  })
  settingsApi.listLlmEndpoints.mockResolvedValue([
    {
      id: 'ep-1',
      workspace_id: 'ws-1',
      name: '默认模型',
      provider: 'OPENAI_COMPAT',
      tier: 'TIER_2_WORKHORSE',
      base_url: 'https://llm.example.com/v1',
      model_name: 'deepseek-flash',
      secret_vault_id: null,
      weight: 100,
      health_status: 'HEALTHY',
      cooldown_until: null,
      created_at: '2025-01-01T00:00:00Z',
    },
  ])
})


describe('WorkbenchPage 规划引擎全局视图', () => {
  it('点击「规划引擎 · 全局研判」展示线索汇总与派发决策，并可跳转对应分支', async () => {
    const dispatchPlan = makeCheckpoint({
      id: 'cp-dispatch',
      parent_id: 'cp-plan',
      node_type: 'PLAN',
      branch_name: 'main',
      created_at: '2025-01-01T00:00:08Z',
      state_snapshot: {
        working_memory_summary: '初始测绘完成，发现前端 JS 与后台接口线索',
        active_goals: ['深度挖掘目标站点'],
        discovered_clues: [
          { kind: 'js', value: '/assets/app.js' },
          { kind: 'api_base', value: 'https://target.example/zcy-admin' },
        ],
      },
      payload: {
        finalized: true,
        summary: '初始测绘完成，派发 2 个探索方向',
        dispatched_branches: ['前端 JS 路由与接口提取', '后台接口与鉴权排查（/zcy-admin）'],
        decision: {
          action: 'dispatch',
          summary: '首页暴露 apiURL 与 JS Bundle，拆分方向深挖',
          branches: [
            { title: '前端 JS 路由与接口提取', objective: '拉取 app.js 提取全部 API 路由' },
            {
              title: '后台接口与鉴权排查（/zcy-admin）',
              objective: '验证未授权访问与越权',
            },
          ],
        },
      },
    })
    const branchTool = makeCheckpoint({
      id: 'cp-branch-tool',
      parent_id: 'cp-dispatch',
      node_type: 'TOOL_CALL',
      branch_name: 'auto-js-1',
      created_at: '2025-01-01T00:00:09Z',
      payload: {
        tool: 'replay_http',
        arguments: { method: 'GET', url: 'https://target.example/assets/app.js' },
        result: { status_code: 200, body_excerpt: 'var api = "/api/v1/users";' },
        duration_ms: 33,
      },
    })
    serverCheckpoints = [plan, dispatchPlan, branchTool]
    api.listExplorationBranches.mockResolvedValue([
      {
        id: 'br-auto-1',
        engagement_id: 'eng-1',
        branch_name: 'auto-js-1',
        title: '前端 JS 路由与接口提取',
        objective: '拉取 app.js 提取全部 API 路由',
        source: 'AUTO',
        status: 'RUNNING',
        priority: 10,
        steps: 1,
        summary: null,
        created_at: '2025-01-01T00:00:08Z',
        updated_at: '2025-01-01T00:00:09Z',
      },
      {
        id: 'br-auto-2',
        engagement_id: 'eng-1',
        branch_name: 'auto-api-2',
        title: '后台接口与鉴权排查（/zcy-admin）',
        objective: '验证未授权访问与越权',
        source: 'AUTO',
        status: 'PENDING',
        priority: 20,
        steps: 0,
        summary: null,
        created_at: '2025-01-01T00:00:08Z',
        updated_at: '2025-01-01T00:00:08Z',
      },
    ])
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })

    const plannerButton = screen.getByTestId('planner-view-button')
    fireEvent.click(plannerButton)
    expect(plannerButton).toHaveAttribute('aria-pressed', 'true')
    const plannerStream = screen.getByTestId('planner-stream')
    expect(plannerStream).toHaveTextContent('规划引擎')
    expect(plannerStream).toHaveTextContent('已提取攻击面线索')
    expect(plannerStream).toHaveTextContent('/assets/app.js')
    expect(plannerStream).toHaveTextContent('https://target.example/zcy-admin')
    expect(plannerStream).toHaveTextContent('首页暴露 apiURL 与 JS Bundle，拆分方向深挖')
    expect(plannerStream).toHaveTextContent('拉取 app.js 提取全部 API 路由')
    expect(plannerStream).toHaveTextContent('初始测绘完成，派发 2 个探索方向')
    expect(screen.queryByTestId('conversation-stream')).not.toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: '进入分支 前端 JS 路由与接口提取' }),
    )
    expect(screen.getByTestId('planner-view-button')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByTestId('planner-stream')).not.toBeInTheDocument()
    const stream = screen.getByTestId('conversation-stream')
    expect(stream).toHaveTextContent('https://target.example/assets/app.js')
    expect(within(stream).queryByText('初始测绘完成，派发 2 个探索方向')).not.toBeInTheDocument()
    const branchButton = screen.getByTestId('branch-button-auto-js-1')
    expect(branchButton).toHaveAttribute('aria-pressed', 'true')
  })
})
