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
    ...overrides,
  }
  return { ...render(<OutlineSidebar {...props} />), props }
}

describe('OutlineSidebar 执行大纲', () => {
  it('展示 Strategist 规划摘要、分支状态点与步数', () => {
    const { props } = renderSidebar()
    expect(screen.getByText('规划状态')).toBeInTheDocument()
    expect(screen.getByText('规划引擎')).toBeInTheDocument()
    expect(screen.getByText('枚举订单接口 · 确认越权访问')).toBeInTheDocument()

    const mainButton = screen.getByRole('button', { name: /main/ })
    expect(mainButton).toHaveAttribute('aria-pressed', 'true')
    expect(mainButton).toHaveTextContent('3 步')
    expect(within(mainButton).getByLabelText('运行中')).toBeInTheDocument()

    const forkButton = screen.getByRole('button', { name: /bypass-waf/ })
    expect(forkButton).toHaveTextContent('5 步')
    expect(within(forkButton).getByLabelText('已停滞')).toBeInTheDocument()

    fireEvent.click(forkButton)
    expect(props.onBranchSelect).toHaveBeenCalledWith('bypass-waf')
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
