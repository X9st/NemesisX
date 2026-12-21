import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { OutlineSidebar } from '@/features/workbench/components/OutlineSidebar'
import { makeCheckpoint, makeFinding } from '@/test/fixtures'

const mainPlan = makeCheckpoint({
  id: 'cp-main',
  node_type: 'PLAN',
  branch_name: 'main',
  state_snapshot: {
    active_goals: ['枚举订单接口', '确认越权访问'],
    step_count: 3,
  },
  payload: { summary: '主路径规划' },
})

const forkTool = makeCheckpoint({
  id: 'cp-fork',
  parent_id: 'cp-main',
  node_type: 'TOOL_CALL',
  branch_name: 'bypass-waf',
  state_snapshot: { step_count: 5 },
  payload: { tool: 'http_request', arguments: { method: 'GET', url: '/api/orders' } },
})

const lowFinding = makeFinding({
  id: 'f-low',
  title: '响应头缺少 CSP',
  severity: 'LOW',
  created_at: '2025-01-01T00:00:01Z',
})
const criticalFinding = makeFinding({
  id: 'f-critical',
  title: '订单接口 SQL 注入',
  severity: 'CRITICAL',
  checkpoint_node_id: 'cp-main',
  created_at: '2025-01-01T00:00:02Z',
})
const highFinding = makeFinding({
  id: 'f-high',
  title: '越权读取他人订单',
  severity: 'HIGH',
  checkpoint_node_id: 'cp-main',
  created_at: '2025-01-01T00:00:03Z',
})

const mainBranchMeta = {
  id: 'br-main',
  engagement_id: 'eng-1',
  branch_name: 'main',
  title: '综合测绘主任务',
  objective: '综合测绘',
  source: 'AUTO' as const,
  status: 'RUNNING' as const,
  priority: 100,
  steps: 3,
  summary: null,
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
}

function renderSidebar(overrides: Partial<Parameters<typeof OutlineSidebar>[0]> = {}) {
  const props: Parameters<typeof OutlineSidebar>[0] = {
    collapsed: false,
    onToggle: vi.fn(),
    checkpoints: [mainPlan, forkTool],
    status: 'RUNNING',
    branchFilter: 'all',
    onBranchSelect: vi.fn(),
    findings: [lowFinding, highFinding, criticalFinding],
    onFindingSelect: vi.fn(),
    scrollToFindingsToken: 0,
    plannerSelected: false,
    onPlannerSelect: vi.fn(),
    ...overrides,
  }
  return { ...render(<OutlineSidebar {...props} />), props }
}

describe('OutlineSidebar 执行大纲', () => {
  it('三层大纲：主 Agent 默认选中，规划引擎展示决策次数，执行节点单行展示状态图标/序号/中文标题', () => {
    const { props } = renderSidebar({
      branchFilter: 'all',
      branchMeta: [mainBranchMeta],
    })
    expect(screen.getByText('主 Agent')).toBeInTheDocument()
    expect(screen.getByText('规划引擎')).toBeInTheDocument()
    expect(screen.getByText('执行节点 (Workers)')).toBeInTheDocument()
    expect(screen.queryByText('探索路径')).not.toBeInTheDocument()
    expect(screen.queryByText('主探索路径')).not.toBeInTheDocument()
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
    expect(screen.queryByText('当前协作状态')).not.toBeInTheDocument()

    const mainAgent = screen.getByTestId('main-agent-button')
    expect(mainAgent).toHaveTextContent('主 Agent · 会话 #1')
    expect(mainAgent).toHaveAttribute('aria-pressed', 'true')
    expect(mainAgent).toHaveClass('bg-slate-100', 'rounded-lg')

    const plannerButton = screen.getByTestId('planner-view-button')
    expect(plannerButton).toHaveTextContent('规划引擎 · 态势研判')
    expect(plannerButton).toHaveTextContent('0 次决策')
    expect(plannerButton).toHaveAttribute('aria-pressed', 'false')

    const mainButton = screen.getByTestId('branch-button-main')
    expect(mainButton).toHaveAttribute('aria-pressed', 'false')
    expect(mainButton).toHaveTextContent('#1')
    expect(mainButton).toHaveTextContent('综合测绘主任务')
    expect(within(mainButton).getByLabelText('运行中')).toBeInTheDocument()
    expect(mainButton).toHaveAttribute('title', expect.stringContaining('底层分支 ID：main'))
    expect(mainButton).not.toHaveTextContent('自动规划')
    expect(mainButton).not.toHaveTextContent('步')

    const forkButton = screen.getByTestId('branch-button-bypass-waf')
    expect(forkButton).toHaveTextContent('#2')
    expect(forkButton).toHaveTextContent('bypass-waf')
    expect(within(forkButton).getByLabelText('已停滞')).toBeInTheDocument()
    expect(forkButton).not.toHaveTextContent('步')

    fireEvent.click(forkButton)
    expect(props.onBranchSelect).toHaveBeenCalledWith('bypass-waf')
  })

  it('主分支无标题时回退为「主任务」，不再出现「主探索路径」', () => {
    renderSidebar({ checkpoints: [mainPlan], branchMeta: [], findings: [] })
    const mainButton = screen.getByTestId('branch-button-main')
    expect(mainButton).toHaveTextContent('#1')
    expect(mainButton).toHaveTextContent('主任务')
    expect(mainButton).not.toHaveTextContent('主探索路径')
  })

  it('没有漏洞时不渲染漏洞区（无标题、无占位、无加载文案）', () => {
    renderSidebar({ findings: [] })
    expect(screen.queryByTestId('outline-findings')).not.toBeInTheDocument()
    expect(screen.queryByText('已发现漏洞')).not.toBeInTheDocument()
    expect(screen.queryByText('尚未发现漏洞')).not.toBeInTheDocument()
    expect(screen.queryByText('正在加载漏洞…')).not.toBeInTheDocument()
  })

  it('有漏洞时按严重等级列出并支持点击定位', () => {
    const { props } = renderSidebar()
    expect(screen.getByTestId('outline-findings')).toBeInTheDocument()
    expect(screen.getByText('已发现漏洞')).toBeInTheDocument()
    const items = screen.getAllByTestId('outline-finding-item')
    expect(items).toHaveLength(3)
    expect(items[0]).toHaveTextContent('严重')
    expect(items[0]).toHaveTextContent('订单接口 SQL 注入')
    expect(items[1]).toHaveTextContent('高危')
    expect(items[1]).toHaveTextContent('越权读取他人订单')
    expect(items[2]).toHaveTextContent('低危')
    expect(items[2]).toHaveTextContent('响应头缺少 CSP')

    fireEvent.click(items[1])
    expect(props.onFindingSelect).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'f-high' }),
    )
  })

  it('主 Agent 与执行节点选中互斥高亮；新建/选择主 Agent 回调解绑正确', () => {
    const onAgentSelect = vi.fn()
    const onNewAgentSession = vi.fn()
    const { rerender, props } = renderSidebar({
      branchFilter: 'bypass-waf',
      onAgentSelect,
      onNewAgentSession,
    })
    const forkButton = screen.getByTestId('branch-button-bypass-waf')
    expect(forkButton).toHaveAttribute('aria-pressed', 'true')
    expect(forkButton).toHaveClass('bg-slate-100', 'rounded-lg')
    expect(screen.getByTestId('branch-button-main')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByTestId('main-agent-button')).toHaveAttribute('aria-pressed', 'false')

    fireEvent.click(screen.getByTestId('main-agent-button'))
    expect(onAgentSelect).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByTestId('new-agent-button'))
    expect(onNewAgentSession).toHaveBeenCalledTimes(1)

    rerender(
      <OutlineSidebar
        {...props}
        branchFilter="all"
        onAgentSelect={onAgentSelect}
        onNewAgentSession={onNewAgentSession}
      />,
    )
    expect(screen.getByTestId('main-agent-button')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('branch-button-bypass-waf')).toHaveAttribute(
      'aria-pressed',
      'false',
    )
  })

  it('规划引擎 · 态势研判为独立视图，点击回调并展示决策次数角标', () => {
    const finalPlan = makeCheckpoint({
      id: 'cp-final',
      parent_id: 'cp-main',
      node_type: 'PLAN',
      branch_name: 'main',
      created_at: '2025-01-01T00:00:10Z',
      payload: { finalized: true, summary: '阶段结论', decision: { action: 'dispatch' } },
    })
    const onPlannerSelect = vi.fn()
    const { rerender } = renderSidebar({
      checkpoints: [mainPlan, finalPlan, forkTool],
      status: 'RUNNING',
      plannerSelected: false,
      onPlannerSelect,
    })
    const plannerButton = screen.getByTestId('planner-view-button')
    expect(plannerButton).toHaveTextContent('规划引擎 · 态势研判')
    expect(plannerButton).toHaveTextContent('1 次决策')
    expect(plannerButton).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(plannerButton)
    expect(onPlannerSelect).toHaveBeenCalledTimes(1)

    rerender(
      <OutlineSidebar
        collapsed={false}
        onToggle={vi.fn()}
        checkpoints={[mainPlan, finalPlan, forkTool]}
        status="RUNNING"
        branchFilter="planner"
        onBranchSelect={vi.fn()}
        findings={[]}
        onFindingSelect={vi.fn()}
        plannerSelected
        onPlannerSelect={onPlannerSelect}
      />,
    )
    const selectedPlanner = screen.getByTestId('planner-view-button')
    expect(selectedPlanner).toHaveAttribute('aria-pressed', 'true')
    expect(selectedPlanner).toHaveClass('bg-slate-100')
    expect(screen.getByTestId('branch-button-main')).toHaveAttribute('aria-pressed', 'false')
  })

  it('执行节点头部提供待探索分支跳过与只读暂停，优先跳过当前选中的待探索分支', () => {
    const onBranchSkip = vi.fn()
    const branchMeta = [
      {
        id: 'br-p1',
        engagement_id: 'eng-1',
        branch_name: 'auto-pending-1',
        title: '待探索方向一',
        objective: '待执行',
        source: 'AUTO' as const,
        status: 'PENDING' as const,
        priority: 10,
        steps: 0,
        summary: null,
        created_at: '2025-01-01T00:00:01Z',
        updated_at: '2025-01-01T00:00:01Z',
      },
      {
        id: 'br-p2',
        engagement_id: 'eng-1',
        branch_name: 'auto-pending-2',
        title: '待探索方向二',
        objective: '待执行',
        source: 'AUTO' as const,
        status: 'PENDING' as const,
        priority: 20,
        steps: 0,
        summary: null,
        created_at: '2025-01-01T00:00:02Z',
        updated_at: '2025-01-01T00:00:02Z',
      },
      {
        id: 'br-c',
        engagement_id: 'eng-1',
        branch_name: 'auto-done',
        title: '完成方向',
        objective: '已完成',
        source: 'AUTO' as const,
        status: 'COMPLETED' as const,
        priority: 30,
        steps: 2,
        summary: 'done',
        created_at: '2025-01-01T00:00:03Z',
        updated_at: '2025-01-01T00:00:03Z',
      },
    ]
    const { rerender, props } = renderSidebar({
      checkpoints: [mainPlan],
      branchMeta,
      onBranchSkip,
      branchFilter: 'all',
    })
    const pauseButton = screen.getByRole('button', { name: '暂停执行节点（只读视图）' })
    expect(pauseButton).toBeDisabled()
    expect(screen.queryByTestId('branch-skip-auto-done')).not.toBeInTheDocument()

    fireEvent.click(screen.getByTestId('branch-skip-auto-pending-1'))
    expect(onBranchSkip).toHaveBeenCalledWith('auto-pending-1')

    rerender(<OutlineSidebar {...props} branchFilter="auto-pending-2" />)
    expect(screen.queryByTestId('branch-skip-auto-pending-1')).not.toBeInTheDocument()
    fireEvent.click(screen.getByTestId('branch-skip-auto-pending-2'))
    expect(onBranchSkip).toHaveBeenCalledWith('auto-pending-2')
  })

  it('顶部只保留极简标题与紧凑 Token 统计，移除协作状态与规划状态区块', () => {
    renderSidebar({ promptTokens: 112000, cachedTokens: 45000, completionTokens: 12300 })
    const aside = screen.getByLabelText('执行大纲')
    expect(aside).toHaveClass('bg-white', 'rounded-xl', 'border', 'border-slate-200/80')
    expect(aside).toHaveTextContent('执行大纲')
    expect(aside).toHaveTextContent('入 112K · 缓 45K · 出 12.3K')
    expect(screen.queryByTestId('collaboration-status')).not.toBeInTheDocument()
    expect(screen.queryByTestId('role-chip-executor')).not.toBeInTheDocument()
    expect(screen.queryByText('当前协作状态')).not.toBeInTheDocument()
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
  })

  it('折叠态只保留展开按钮，并可在滚动信号更新时定位到漏洞区', () => {
    const scrollSpy = vi.fn()
    Object.defineProperty(Element.prototype, 'scrollIntoView', {
      value: scrollSpy,
      writable: true,
      configurable: true,
    })
    const onToggle = vi.fn()
    const collapsedRender = render(
      <OutlineSidebar
        collapsed
        onToggle={onToggle}
        checkpoints={[mainPlan]}
        status="RUNNING"
        branchFilter="all"
        onBranchSelect={vi.fn()}
        findings={[]}
        onFindingSelect={vi.fn()}
      />,
    )
    expect(screen.queryByTestId('main-agent-button')).not.toBeInTheDocument()
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '展开执行大纲' }))
    expect(onToggle).toHaveBeenCalled()
    collapsedRender.unmount()

    const { rerender } = renderSidebar({ findings: [], scrollToFindingsToken: 0 })
    rerender(
      <OutlineSidebar
        collapsed={false}
        onToggle={vi.fn()}
        checkpoints={[mainPlan]}
        status="RUNNING"
        branchFilter="all"
        onBranchSelect={vi.fn()}
        findings={[]}
        onFindingSelect={vi.fn()}
        scrollToFindingsToken={1}
      />,
    )
    expect(scrollSpy).not.toHaveBeenCalled()

    rerender(
      <OutlineSidebar
        collapsed={false}
        onToggle={vi.fn()}
        checkpoints={[mainPlan]}
        status="RUNNING"
        branchFilter="all"
        onBranchSelect={vi.fn()}
        findings={[highFinding]}
        onFindingSelect={vi.fn()}
        scrollToFindingsToken={2}
      />,
    )
    expect(scrollSpy).toHaveBeenCalled()
  })
})
