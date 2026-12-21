import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  getEngagement: vi.fn(),
  listCheckpoints: vi.fn(),
  listExplorationBranches: vi.fn(),
  skipExplorationBranch: vi.fn(),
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
  report_md: [
    '## 漏洞描述',
    '订单查询接口存在 SQL 注入漏洞。',
    '## 前置条件',
    '无需登录，匿名可达。',
    '## 复现步骤',
    '1. 发送以下请求。',
    '```http',
    'POST /api/orders HTTP/1.1',
    'Host: target.example',
    '```',
    '## 危害',
    '可读取数据库敏感数据。',
    '## 修复与建议',
    '使用参数化查询。',
  ].join('\n\n'),
  evidence_request: {
    method: 'POST',
    url: 'https://target.example/api/orders?id=1',
    headers: { 'Content-Type': 'application/json' },
    body: '{"id":1}',
    status_code: 200,
    evidence_sha256: null,
  },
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

describe('WorkbenchPage 工作台核心交互', () => {
  it('移除底部抽屉（仅保留主输入框），战果胶囊可展开大纲并在右侧查看 HTTP 流量', async () => {
    const scrollSpy = vi.fn()
    Object.defineProperty(Element.prototype, 'scrollIntoView', {
      value: scrollSpy,
      writable: true,
      configurable: true,
    })
    useLayoutStore.setState({ outlineCollapsed: true })
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    expect(screen.getByTestId('conversation-stream')).toBeInTheDocument()
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
    // No bottom drawer / old tabs at all.
    expect(screen.queryByRole('region', { name: '底部抽屉' })).not.toBeInTheDocument()
    expect(screen.queryByText('沙箱终端')).not.toBeInTheDocument()
    expect(screen.queryByText('AI 助手')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /底部抽屉/ })).not.toBeInTheDocument()
    expect(screen.getByLabelText('任务指挥输入框')).toBeInTheDocument()

    const capsules = screen.getByRole('group', { name: '任务战果' })
    expect(capsules).toHaveTextContent('资产 1')
    expect(capsules).toHaveTextContent('漏洞 1')
    expect(within(capsules).getByTitle('存在高危或严重漏洞')).toBeInTheDocument()

    fireEvent.click(within(capsules).getByRole('button', { name: /漏洞/ }))
    expect(await screen.findByTestId('outline-findings')).toBeInTheDocument()
    expect(screen.getByText('已发现漏洞')).toBeInTheDocument()
    await waitFor(() => expect(scrollSpy).toHaveBeenCalled())

    fireEvent.click(within(capsules).getByRole('button', { name: /流量/ }))
    const drawer = await screen.findByTestId('inspector-drawer')
    expect(within(drawer).getByRole('tab', { name: /HTTP 流量/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  })

  it('Token 预算耗尽的 COMPLETED 任务不再展示全宽横幅，可在顶栏一键解除限制并继续', async () => {
    const exhausted = makeEngagement({
      id: 'eng-1',
      workspace_id: 'ws-1',
      name: '订单系统评估',
      status: 'COMPLETED',
      terminal_reason: 'TOKEN_BUDGET_EXCEEDED',
      token_usage: {
        prompt_tokens: 88000,
        cached_tokens: 40000,
        completion_tokens: 20000,
        total_tokens: 108000,
      },
    })
    api.getEngagement.mockResolvedValue(exhausted)
    api.controlEngagement.mockResolvedValue(exhausted)
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    expect(screen.queryByText('任务已提前收尾')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('group', { name: '任务战果' })).toHaveTextContent(
      '入 88K · 缓 40K · 出 20K',
    )

    fireEvent.click(screen.getByRole('button', { name: '解除限制并继续' }))
    await waitFor(() =>
      expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'resume', { tokenBudget: 0 }),
    )
    expect(toastMock.toast.success).toHaveBeenCalledWith('已解除 Token 预算限制，任务继续执行')
  })

  it('浅灰背景与双圆角悬浮卡片：大纲展示紧凑 Token 统计，移除顶部横幅与冗余区块', async () => {
    const cancelled = makeEngagement({
      id: 'eng-1',
      workspace_id: 'ws-1',
      name: '订单系统评估',
      status: 'CANCELLED',
      terminal_reason: 'USER_CANCELLED',
      token_usage: {
        prompt_tokens: 112000,
        cached_tokens: 45000,
        completion_tokens: 12300,
        total_tokens: 124300,
      },
    })
    api.getEngagement.mockResolvedValue(cancelled)
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    const outline = screen.getByLabelText('执行大纲')
    const main = screen.getByTestId('workbench-main')
    expect(outline).toHaveClass('bg-white', 'rounded-xl', 'border', 'border-slate-200/80')
    expect(outline).toHaveTextContent('入 112K · 缓 45K · 出 12.3K')
    expect(main).toHaveClass('bg-white', 'rounded-xl', 'border', 'border-slate-200/80')
    expect(main.parentElement).toHaveClass('p-3', 'gap-3')
    expect(main.closest('.workbench-light')).toHaveClass('bg-[#F8F9FA]')
    expect(screen.queryByText('任务已终止')).not.toBeInTheDocument()
    expect(screen.queryByText('当前实时事件来自探索路径')).not.toBeInTheDocument()
    expect(screen.queryByTestId('collaboration-status')).not.toBeInTheDocument()
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试 / 继续' })).toHaveClass(
      'bg-slate-900',
      'text-white',
    )
  })

  it('点击大纲漏洞默认展示漏洞报告，HTTP 流量 Tab 自动回填真实触发请求', async () => {
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    const findingItem = await screen.findByTestId('outline-finding-item')
    fireEvent.click(findingItem)
    const drawer = await screen.findByTestId('inspector-drawer')
    const reportTab = within(drawer).getByRole('tab', { name: '漏洞报告' })
    expect(reportTab).toHaveAttribute('aria-selected', 'true')
    const report = within(drawer).getByTestId('finding-report')
    for (const heading of ['漏洞描述', '前置条件', '复现步骤', '危害', '修复与建议']) {
      expect(within(report).getByRole('heading', { name: heading })).toBeInTheDocument()
    }
    expect(within(report).getByText('订单 SQL 注入')).toBeInTheDocument()

    fireEvent.click(within(drawer).getByRole('tab', { name: /HTTP 流量/ }))
    const editor = await within(drawer).findByTestId('monaco-editor-mock')
    expect(editor).toHaveTextContent('"url": "https://target.example/api/orders?id=1"')
    expect(editor).toHaveTextContent('"method": "POST"')
    expect(editor).not.toHaveTextContent('"url": ""')
  })

  it('点击对话流中的漏洞卡片默认打开右侧漏洞报告', async () => {
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    const stream = screen.getByTestId('conversation-stream')
    fireEvent.click(await within(stream).findByText('订单 SQL 注入'))
    const drawer = await screen.findByTestId('inspector-drawer')
    expect(within(drawer).getByRole('tab', { name: '漏洞报告' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(within(drawer).getByTestId('finding-report')).toBeInTheDocument()
  })

  it('右侧节点详情默认收起，点击工具卡片滑出并在关闭后收起', async () => {
    const toolNode = makeCheckpoint({
      id: 'cp-tool',
      parent_id: 'cp-finding',
      node_type: 'TOOL_CALL',
      branch_name: 'main',
      created_at: '2025-01-01T00:00:03Z',
      payload: {
        tool: 'replay_http',
        arguments: {
          method: 'GET',
          url: 'https://target.example/api/orders',
          headers: { Cookie: 'sid=secret' },
        },
        result: { status_code: 200, body_excerpt: '{"ok":true}', blocked: false },
        duration_ms: 128,
        action_hash: 'raw-action-hash-123',
      },
    })
    serverCheckpoints = [plan, findingNode, toolNode]
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    expect(screen.queryByTestId('inspector-drawer')).not.toBeInTheDocument()
    expect(screen.queryByText('节点详情')).not.toBeInTheDocument()
    const metaBar = screen.getByTestId('conversation-meta-bar')
    expect(metaBar).toHaveTextContent('订单系统评估')
    expect(metaBar).toHaveTextContent('deepseek-flash')

    fireEvent.click(
      within(screen.getByTestId('tool-call-card')).getByRole('button', {
        name: '查看节点详情 replay_http',
      }),
    )
    const drawer = await screen.findByTestId('inspector-drawer')
    expect(within(drawer).getByText('节点详情')).toBeInTheDocument()
    expect(within(drawer).getByText('执行动作')).toBeInTheDocument()
    expect(within(drawer).getByText('HTTP 请求')).toBeInTheDocument()
    expect(within(drawer).getByText('目标地址')).toBeInTheDocument()
    expect(within(drawer).getByText('GET https://target.example/api/orders')).toBeInTheDocument()
    expect(within(drawer).getByText('响应状态')).toBeInTheDocument()
    expect(within(drawer).getByText('200')).toBeInTheDocument()
    expect(within(drawer).getByText('耗时 128 ms')).toBeInTheDocument()
    expect(within(drawer).getByText('结果摘要')).toBeInTheDocument()
    expect(drawer).toHaveTextContent('{"ok":true}')
    expect(within(drawer).queryByText('raw-action-hash-123')).not.toBeInTheDocument()
    expect(within(drawer).queryByText(/sid=secret/)).not.toBeInTheDocument()

    fireEvent.click(within(drawer).getByRole('button', { name: '查看原始技术数据' }))
    expect(within(drawer).getByText(/raw-action-hash-123/)).toBeInTheDocument()

    fireEvent.click(within(drawer).getByRole('button', { name: '关闭节点详情' }))
    expect(screen.queryByTestId('inspector-drawer')).not.toBeInTheDocument()
  })

  it('FAILED 状态不再展示大红框横幅，顶栏提供重试且底部支持带新指令重试', async () => {
    const failed = makeEngagement({
      id: 'eng-1',
      workspace_id: 'ws-1',
      name: '订单系统评估',
      status: 'FAILED',
      terminal_reason: 'INVALID_AGENT_OUTPUT',
    })
    api.getEngagement.mockResolvedValue(failed)
    api.controlEngagement.mockResolvedValue(failed)
    api.submitIntervention.mockImplementation(async () => {
      const human = makeCheckpoint({
        id: 'cp-human-retry',
        parent_id: 'cp-finding',
        node_type: 'HUMAN_INTERVENTION',
        branch_name: 'cmd-retry',
        created_at: '2025-01-01T00:00:09Z',
        payload: { instruction_override: '补充只读探测后重试' },
      })
      serverCheckpoints = [...serverCheckpoints, human]
      return human
    })
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    expect(screen.queryByText('任务已中断')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByTestId('command-input-bar')).toHaveTextContent('带新指令重试')

    fireEvent.click(screen.getByRole('button', { name: '重试 / 继续' }))
    await waitFor(() =>
      expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'resume'),
    )

    const input = screen.getByLabelText('任务指挥输入框')
    expect(input).not.toBeDisabled()
    fireEvent.change(input, { target: { value: '补充只读探测后重试' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() =>
      expect(api.submitIntervention).toHaveBeenCalledWith('eng-1', {
        instruction: '补充只读探测后重试',
        branch_name: 'main',
      }),
    )
    expect(toastMock.toast.success).toHaveBeenCalledWith('已携带新指令重试任务')
  })

  it('COMPLETED 状态输入框可用，发送指令后自动唤醒任务继续执行', async () => {
    const completed = makeEngagement({
      id: 'eng-1',
      workspace_id: 'ws-1',
      name: '订单系统评估',
      status: 'COMPLETED',
    })
    api.getEngagement.mockResolvedValue(completed)
    api.submitIntervention.mockImplementation(async () => {
      const human = makeCheckpoint({
        id: 'cp-human-wake',
        parent_id: 'cp-finding',
        node_type: 'HUMAN_INTERVENTION',
        branch_name: 'cmd-wake',
        created_at: '2025-01-01T00:00:11Z',
        payload: { instruction_override: '继续深入挖掘 /zcy-admin 和前端 JS 接口' },
      })
      serverCheckpoints = [...serverCheckpoints, human]
      return human
    })
    const { unmount } = renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    const input = screen.getByLabelText('任务指挥输入框')
    expect(input).not.toBeDisabled()
    expect(screen.getByText('唤醒并继续')).toBeInTheDocument()

    fireEvent.change(input, {
      target: { value: '继续深入挖掘 /zcy-admin 和前端 JS 接口' },
    })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() =>
      expect(api.submitIntervention).toHaveBeenCalledWith('eng-1', {
        instruction: '继续深入挖掘 /zcy-admin 和前端 JS 接口',
        branch_name: 'main',
      }),
    )
    expect(toastMock.toast.success).toHaveBeenCalledWith('指令已提交，任务已唤醒继续执行')
    unmount()

    api.submitIntervention.mockClear()
    const archived = makeEngagement({
      id: 'eng-1',
      workspace_id: 'ws-1',
      name: '订单系统评估',
      status: 'ARCHIVED',
    })
    api.getEngagement.mockResolvedValue(archived)
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    expect(screen.getByLabelText('任务指挥输入框')).toBeDisabled()
    expect(screen.getByText('任务已归档，无法发送指挥指令')).toBeInTheDocument()
  })

  it('执行大纲展示规划引擎自动派发的探索方向（中文标题 + 自动规划来源）', async () => {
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
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    const autoButton = await screen.findByRole('button', {
      name: /前端 JS 路由与接口提取/,
    })
    expect(autoButton).toHaveTextContent('自动规划')
    expect(within(autoButton).getByLabelText('待探索')).toBeInTheDocument()
    expect(autoButton).toHaveAttribute('title', expect.stringContaining('底层分支 ID：auto-js-1'))
    expect(autoButton).not.toHaveTextContent('auto-js-1')
  })

  it('点击标题右侧详情按钮从右侧滑出任务详情抽屉', async () => {
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
    fireEvent.click(screen.getByRole('button', { name: '查看任务详情与配置' }))
    const drawer = await screen.findByRole('dialog', { name: '任务详情与配置' })
    expect(drawer).toHaveTextContent('任务描述与指令备注')
    expect(drawer).toHaveTextContent('运行配置')
    expect(within(drawer).getByRole('button', { name: '编辑配置' })).toBeInTheDocument()
  })

  it('SECURITY_AUDITOR 隐藏任务指挥输入框', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByRole('heading', { name: '订单系统评估' })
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
})
