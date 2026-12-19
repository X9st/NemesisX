import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  getEngagement: vi.fn(),
  listCheckpoints: vi.fn(),
  submitIntervention: vi.fn(),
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
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/engagements', () => api)
vi.mock('@/api/findings', () => findingsApi)
vi.mock('@/api/assets', () => assetsApi)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@/hooks/useEventStream', () => ({ useEventStream: () => 'live' as const }))
vi.mock('@/components/MonacoEditor', () => ({ MonacoEditor: () => null }))
vi.mock('@/features/workbench/components/AttackGraph', () => ({
  AttackGraph: ({ checkpoints }: { checkpoints: unknown[] }) => (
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
  findingsApi.listFindings.mockResolvedValue([finding])
  assetsApi.queryAssets.mockResolvedValue({
    items: [asset],
    aggregates: { total: 1, by_type: { WEB_APP: 1 }, by_source: { DISCOVERED: 1 }, max_risk: 0, avg_risk: 0 },
  })
})

describe('WorkbenchPage 工作台核心交互', () => {
  it('默认对话流，战果胶囊可展开大纲并切回实时流量抽屉', async () => {
    const scrollSpy = vi.fn()
    Object.defineProperty(Element.prototype, 'scrollIntoView', {
      value: scrollSpy,
      writable: true,
      configurable: true,
    })
    useLayoutStore.setState({ outlineCollapsed: true })
    renderPage()
    await screen.findByText('订单系统评估')
    expect(screen.getByTestId('conversation-stream')).toBeInTheDocument()
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '展开底部抽屉' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /实时流量/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )

    const capsules = screen.getByRole('group', { name: '任务战果' })
    expect(capsules).toHaveTextContent('资产 1')
    expect(capsules).toHaveTextContent('漏洞 1')
    expect(within(capsules).getByTitle('存在高危或严重漏洞')).toBeInTheDocument()

    fireEvent.click(within(capsules).getByRole('button', { name: /漏洞/ }))
    expect(await screen.findByText('规划状态')).toBeInTheDocument()
    await waitFor(() => expect(scrollSpy).toHaveBeenCalled())

    fireEvent.click(screen.getByRole('tab', { name: /沙箱终端/ }))
    fireEvent.click(screen.getByRole('button', { name: '收起底部抽屉' }))
    expect(screen.getByRole('button', { name: '展开底部抽屉' })).toBeInTheDocument()
    fireEvent.click(within(capsules).getByRole('button', { name: /流量/ }))
    expect(screen.getByRole('tab', { name: /实时流量/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.getByRole('button', { name: '收起底部抽屉' })).toBeInTheDocument()
  })

  it('点击大纲漏洞定位发现节点并联动右侧 HTTP 流量面板', async () => {
    renderPage()
    await screen.findByText('订单系统评估')
    const findingItem = await screen.findByTestId('outline-finding-item')
    fireEvent.click(findingItem)
    const inspectorTab = screen.getByRole('tab', { name: /HTTP 流量/ })
    await waitFor(() => expect(inspectorTab).toHaveAttribute('aria-selected', 'true'))
    expect(screen.getByText('节点详情')).toBeInTheDocument()
  })

  it('SECURITY_AUDITOR 隐藏任务指挥输入框', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('订单系统评估')
    expect(screen.queryByTestId('command-input-bar')).not.toBeInTheDocument()
  })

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
    await screen.findByText('订单系统评估')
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
})
