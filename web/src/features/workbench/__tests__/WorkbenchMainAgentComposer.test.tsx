import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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
vi.mock('@/components/MonacoEditor', async () => {
  const { createElement } = await import('react')
  return {
    MonacoEditor: ({ value }: { value?: string }) =>
      createElement('pre', { 'data-testid': 'monaco-editor-mock' }, value ?? ''),
  }
})
vi.mock('@/features/workbench/components/TopologyCanvas', () => ({
  TopologyCanvas: ({ checkpoints }: { checkpoints: unknown[] }) => (
    <div data-testid="attack-graph">节点 {checkpoints.length}</div>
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
const branchTool = makeCheckpoint({
  id: 'cp-branch-tool',
  parent_id: 'cp-finding',
  node_type: 'TOOL_CALL',
  branch_name: 'auto-js-1',
  created_at: '2025-01-01T00:00:01.5Z',
  payload: {
    tool: 'http_request',
    arguments: { method: 'GET', url: 'https://target.example/assets/app.js' },
    result: { status_code: 200 },
  },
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

let serverCheckpoints = [plan, findingNode, branchTool]

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  serverCheckpoints = [plan, findingNode, branchTool]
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
  api.listExplorationBranches.mockResolvedValue([
    {
      id: 'br-auto-1',
      engagement_id: 'eng-1',
      branch_name: 'auto-js-1',
      title: '前端 JS 路由与接口提取',
      objective: '拉取并解析前端 JS 提取 API 路由',
      source: 'AUTO',
      status: 'PENDING',
      priority: 10,
      steps: 0,
      summary: null,
      created_at: '2025-01-01T00:00:04Z',
      updated_at: '2025-01-01T00:00:04Z',
    },
  ])
  api.uploadEngagementAttachment.mockResolvedValue({
    id: 'att-9',
    engagement_id: 'eng-1',
    filename: 'orders.har',
    content_type: 'application/json',
    size_bytes: 2048,
    sha256: 'abc123',
    text_excerpt: 'GET /api/orders',
    created_at: '2025-01-01T00:00:00Z',
  })
  extensionsApi.listSkills.mockResolvedValue([])
  extensionsApi.listMcpServers.mockResolvedValue([])
  extensionsApi.listCustomTools.mockResolvedValue([])
  runnersApi.listRunners.mockResolvedValue([])
  findingsApi.listFindings.mockResolvedValue([finding])
  assetsApi.queryAssets.mockResolvedValue({
    items: [asset],
    aggregates: {
      total: 1,
      by_type: { WEB_APP: 1 },
      by_source: { DISCOVERED: 1 },
      max_risk: 0,
      avg_risk: 0,
    },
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

describe('WorkbenchPage 主 Agent 输入与附件', () => {
  it('提交指挥指令调用干预接口并立即呈现在对话流', async () => {
    api.submitIntervention.mockImplementation(async () => {
      const human = makeCheckpoint({
        id: 'cp-human-1',
        parent_id: 'cp-finding',
        node_type: 'HUMAN_INTERVENTION',
        branch_name: 'cmd-abc',
        created_at: '2025-01-01T00:00:09Z',
        payload: { instruction_override: '检查订单导出接口' },
      })
      serverCheckpoints = [...serverCheckpoints, human]
      return human
    })
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    const input = screen.getByLabelText('任务指挥输入框')
    fireEvent.change(input, { target: { value: '检查订单导出接口' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() =>
      expect(api.submitIntervention).toHaveBeenCalledWith('eng-1', {
        instruction: '检查订单导出接口',
        branch_name: 'main',
      }),
    )
    const stream = screen.getByTestId('conversation-stream')
    expect(await within(stream).findByText('检查订单导出接口')).toBeInTheDocument()
    expect(within(stream).getByText('我的指令')).toBeInTheDocument()
    expect(toastMock.toast.success).toHaveBeenCalledWith('指令已提交，任务将继续执行')
  })

  it('仅主 Agent 展示输入框；选中规划引擎/执行节点时隐藏并可通过「去主 Agent 干预」返回', async () => {
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    expect(screen.getByLabelText('任务指挥输入框')).toBeInTheDocument()
    expect(screen.getByTestId('main-agent-button')).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByTestId('planner-view-button'))
    expect(screen.getByTestId('planner-stream')).toBeInTheDocument()
    expect(screen.queryByLabelText('任务指挥输入框')).not.toBeInTheDocument()
    expect(screen.queryByTestId('command-input-bar')).not.toBeInTheDocument()
    expect(screen.getByTestId('go-main-agent-button')).toHaveTextContent('去主 Agent 干预')
    expect(screen.getByTestId('main-agent-return-bar')).toHaveTextContent('规划引擎 · 态势研判视图')

    fireEvent.click(screen.getByTestId('go-main-agent-button'))
    expect(screen.queryByTestId('planner-stream')).not.toBeInTheDocument()
    expect(screen.getByLabelText('任务指挥输入框')).toBeInTheDocument()
    expect(screen.getByTestId('main-agent-button')).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByTestId('branch-button-auto-js-1'))
    expect(screen.getByTestId('conversation-stream')).toHaveTextContent('auto-js-1')
    expect(screen.getByTestId('branch-button-auto-js-1')).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.queryByLabelText('任务指挥输入框')).not.toBeInTheDocument()
    expect(screen.getByTestId('go-main-agent-button')).toBeInTheDocument()

    fireEvent.click(screen.getByTestId('go-main-agent-button'))
    const input = screen.getByLabelText('任务指挥输入框')
    expect(input).toBeInTheDocument()
    expect(screen.getByTestId('conversation-stream')).toHaveTextContent('主路径')

    fireEvent.click(screen.getByTestId('new-agent-button'))
    expect(screen.getByLabelText('任务指挥输入框')).toHaveFocus()
  })

  it('携带附件提交：先上传附件再提交干预，attachment_ids 透传且对话流展示附件', async () => {
    api.submitIntervention.mockImplementation(async () => {
      const human = makeCheckpoint({
        id: 'cp-human-attach',
        parent_id: 'cp-finding',
        node_type: 'HUMAN_INTERVENTION',
        branch_name: 'cmd-attach',
        created_at: '2025-01-01T00:00:12Z',
        payload: {
          instruction_override: '结合抓包分析订单接口',
          attachments: [
            {
              id: 'att-9',
              filename: 'orders.har',
              content_type: 'application/json',
              size_bytes: 2048,
              sha256: 'abc123',
              object_key: 'eng-1/att-9',
              text_excerpt: 'GET /api/orders',
            },
          ],
        },
      })
      serverCheckpoints = [...serverCheckpoints, human]
      return human
    })
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })

    const file = new File(['{"log":[]}'], 'orders.har', {
      type: 'application/json',
      lastModified: 1_700_000_000_000,
    })
    fireEvent.change(screen.getByTestId('attachment-file-input'), {
      target: { files: [file] },
    })
    const pill = await screen.findByTestId('pending-attachment')
    expect(pill).toHaveTextContent('orders.har')

    const input = screen.getByLabelText('任务指挥输入框')
    fireEvent.change(input, { target: { value: '结合抓包分析订单接口' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() =>
      expect(api.uploadEngagementAttachment).toHaveBeenCalledWith('eng-1', file),
    )
    await waitFor(() =>
      expect(api.submitIntervention).toHaveBeenCalledWith('eng-1', {
        instruction: '结合抓包分析订单接口',
        branch_name: 'main',
        attachment_ids: ['att-9'],
      }),
    )
    expect(api.uploadEngagementAttachment.mock.invocationCallOrder[0]).toBeLessThan(
      api.submitIntervention.mock.invocationCallOrder[0],
    )
    await waitFor(() =>
      expect(screen.queryByTestId('pending-attachment')).not.toBeInTheDocument(),
    )
    expect(toastMock.toast.success).toHaveBeenCalledWith(
      '指令已提交，任务将继续执行（含 1 个附件）',
    )
    const stream = screen.getByTestId('conversation-stream')
    await waitFor(() => expect(within(stream).getByText('结合抓包分析订单接口')).toBeInTheDocument())
    expect(await within(stream).findByTestId('intervention-attachment')).toHaveTextContent(
      'orders.har',
    )
  })

  it('附件上传失败时保留输入内容与待传附件，不提交干预', async () => {
    api.uploadEngagementAttachment.mockRejectedValue(new Error('附件上传失败：控制面不可达'))
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })

    const file = new File(['zip'], 'evidence.zip', {
      type: 'application/zip',
      lastModified: 1_700_000_000_100,
    })
    fireEvent.change(screen.getByTestId('attachment-file-input'), {
      target: { files: [file] },
    })
    await screen.findByTestId('pending-attachment')

    const input = screen.getByLabelText('任务指挥输入框')
    fireEvent.change(input, { target: { value: '分析压缩包' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() =>
      expect(toastMock.toast.error).toHaveBeenCalledWith('附件上传失败：控制面不可达'),
    )
    expect(api.submitIntervention).not.toHaveBeenCalled()
    expect(input).toHaveValue('分析压缩包')
    expect(screen.getByTestId('pending-attachment')).toHaveTextContent('evidence.zip')
  })
})
