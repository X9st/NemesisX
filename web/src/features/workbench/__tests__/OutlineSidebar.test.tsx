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

function renderSidebar(overrides: Partial<Parameters<typeof OutlineSidebar>[0]> = {}) {
  const props: Parameters<typeof OutlineSidebar>[0] = {
    collapsed: false,
    onToggle: vi.fn(),
    checkpoints: [mainPlan, forkTool],
    status: 'RUNNING',
    branchFilter: 'main',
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
  it('展示极简分组标题、中文分支标题、来源标签、状态图标与步数', () => {
    const { props } = renderSidebar({
      branchMeta: [
        {
          id: 'br-main',
          engagement_id: 'eng-1',
          branch_name: 'main',
          title: '主探索路径',
          objective: '综合测绘',
          source: 'AUTO',
          status: 'RUNNING',
          priority: 100,
          steps: 3,
          summary: null,
          created_at: '2025-01-01T00:00:00Z',
          updated_at: '2025-01-01T00:00:00Z',
        },
      ],
    })
    expect(screen.getByText('规划引擎')).toBeInTheDocument()
    expect(screen.getByText('探索路径')).toBeInTheDocument()
    expect(screen.getByText('已发现漏洞')).toBeInTheDocument()
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
    expect(screen.queryByText('当前协作状态')).not.toBeInTheDocument()

    const mainButton = screen.getByRole('button', { name: /主探索路径/ })
    expect(mainButton).toHaveAttribute('aria-pressed', 'true')
    expect(mainButton).toHaveTextContent('3 步')
    expect(mainButton).toHaveTextContent('自动规划')
    expect(within(mainButton).getByLabelText('运行中')).toBeInTheDocument()
    expect(mainButton).toHaveAttribute('title', expect.stringContaining('底层分支 ID：main'))
    expect(mainButton).not.toHaveTextContent('main')

    const forkButton = screen.getByRole('button', { name: /bypass-waf/ })
    expect(forkButton).toHaveTextContent('5 步')
    expect(within(forkButton).getByLabelText('已停滞')).toBeInTheDocument()

    fireEvent.click(forkButton)
    expect(props.onBranchSelect).toHaveBeenCalledWith('bypass-waf')
  })

  it('展示自动规划与人工指令分支并隐藏底层 cmd 分支 ID', () => {
    const humanCheckpoint = makeCheckpoint({
      id: 'cp-cmd',
      parent_id: 'cp-main',
      node_type: 'HUMAN_INTERVENTION',
      branch_name: 'cmd-641a93a0',
      state_snapshot: { step_count: 2 },
      payload: { instruction_override: '继续深入挖掘 /zcy-admin 和前端 JS 接口' },
    })
    renderSidebar({
      checkpoints: [mainPlan, forkTool, humanCheckpoint],
      branchMeta: [
        {
          id: 'br-auto-1',
          engagement_id: 'eng-1',
          branch_name: 'auto-js-1',
          title: '前端 JS 路由与接口提取',
          objective: '提取接口',
          source: 'AUTO',
          status: 'PENDING',
          priority: 10,
          steps: 0,
          summary: null,
          created_at: '2025-01-01T00:00:04Z',
          updated_at: '2025-01-01T00:00:04Z',
        },
        {
          id: 'br-auto-2',
          engagement_id: 'eng-1',
          branch_name: 'auto-api-2',
          title: '后台接口与鉴权排查（/zcy-admin）',
          objective: '鉴权排查',
          source: 'AUTO',
          status: 'RUNNING',
          priority: 20,
          steps: 4,
          summary: null,
          created_at: '2025-01-01T00:00:05Z',
          updated_at: '2025-01-01T00:00:05Z',
        },
      ],
    })
    const autoButton = screen.getByRole('button', {
      name: /前端 JS 路由与接口提取/,
    })
    expect(autoButton).toHaveTextContent('自动规划')
    expect(autoButton).toHaveTextContent('0 步')
    expect(within(autoButton).getByLabelText('待探索')).toBeInTheDocument()
    expect(autoButton).toHaveAttribute('title', expect.stringContaining('底层分支 ID：auto-js-1'))
    expect(autoButton).not.toHaveTextContent('auto-js-1')

    const apiButton = screen.getByRole('button', {
      name: /后台接口与鉴权排查/,
    })
    expect(within(apiButton).getByLabelText('运行中')).toBeInTheDocument()
    expect(apiButton).toHaveTextContent('4 步')

    const humanButton = screen.getByRole('button', {
      name: /继续深入挖掘 \/zcy-admin 和前端 JS 接口/,
    })
    expect(humanButton).toHaveTextContent('人工指令')
    expect(humanButton).not.toHaveTextContent('cmd-641a93a0')
    expect(humanButton).toHaveAttribute(
      'title',
      expect.stringContaining('底层分支 ID：cmd-641a93a0'),
    )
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

  it('选中探索路径使用圆角灰底高亮，未选中项保持轻量文本', () => {
    renderSidebar({ branchFilter: 'bypass-waf' })
    const selected = screen.getByTestId('branch-button-bypass-waf')
    expect(selected).toHaveAttribute('aria-pressed', 'true')
    expect(selected).toHaveClass('bg-slate-100', 'rounded-lg')
    const mainButton = screen.getByTestId('branch-button-main')
    expect(mainButton).toHaveAttribute('aria-pressed', 'false')
    expect(mainButton).not.toHaveClass('bg-slate-100')
  })

  it('规划引擎 · 全局研判为可点击独立视图，互斥选中并展示决策次数角标', () => {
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
    expect(plannerButton).toHaveTextContent('规划引擎 · 全局研判')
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
    const forkButton = screen.getByRole('button', { name: /bypass-waf/ })
    expect(forkButton).toHaveAttribute('aria-pressed', 'false')
  })

  it('待探索分支悬停可跳过，已完成分支不显示跳过按钮', () => {
    const onBranchSkip = vi.fn()
    const branchMeta = [
      {
        id: 'br-p',
        engagement_id: 'eng-1',
        branch_name: 'auto-pending',
        title: '待探索方向',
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
        id: 'br-c',
        engagement_id: 'eng-1',
        branch_name: 'auto-done',
        title: '完成方向',
        objective: '已完成',
        source: 'AUTO' as const,
        status: 'COMPLETED' as const,
        priority: 20,
        steps: 2,
        summary: 'done',
        created_at: '2025-01-01T00:00:02Z',
        updated_at: '2025-01-01T00:00:03Z',
      },
    ]
    renderSidebar({
      checkpoints: [mainPlan],
      branchMeta,
      onBranchSkip,
    })
    const skipButton = screen.getByTestId('branch-skip-auto-pending')
    fireEvent.click(skipButton)
    expect(onBranchSkip).toHaveBeenCalledWith('auto-pending')
    expect(screen.queryByTestId('branch-skip-auto-done')).not.toBeInTheDocument()
  })

  it('按严重等级列出漏洞并支持点击定位', () => {
    const { props } = renderSidebar()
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
    expect(screen.queryByText('规划状态')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '展开执行大纲' }))
    expect(onToggle).toHaveBeenCalled()
    collapsedRender.unmount()

    const { rerender } = renderSidebar({ scrollToFindingsToken: 0 })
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
        scrollToFindingsToken={1}
      />,
    )
    expect(scrollSpy).toHaveBeenCalled()
  })
})
