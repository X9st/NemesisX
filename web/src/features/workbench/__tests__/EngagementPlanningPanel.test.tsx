import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const engagementApi = vi.hoisted(() => ({
  listEngagementGoals: vi.fn(),
  createEngagementGoal: vi.fn(),
  updateEngagementGoal: vi.fn(),
  deleteEngagementGoal: vi.fn(),
  listEngagementConstraints: vi.fn(),
  createEngagementConstraint: vi.fn(),
  updateEngagementConstraint: vi.fn(),
  deleteEngagementConstraint: vi.fn(),
  listEngagementScopeRules: vi.fn(),
  createEngagementScopeRule: vi.fn(),
  updateEngagementScopeRule: vi.fn(),
  deleteEngagementScopeRule: vi.fn(),
  updateEngagement: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/engagements', () => engagementApi)
vi.mock('@/stores/toastStore', () => toastMock)

import { EngagementPlanningPanel } from '@/features/workbench/components/EngagementPlanningPanel'
import { makeEngagement } from '@/test/fixtures'

const goals = [
  {
    id: 'g1',
    engagement_id: 'eng-1',
    title: '验证订单 SQL 注入',
    vuln_class: 'SQLi',
    status: 'IN_PROGRESS',
    evidence_summary: '待补证据',
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
  },
  {
    id: 'g2',
    engagement_id: 'eng-1',
    title: '确认后台越权写',
    vuln_class: '越权写',
    status: 'ACHIEVED',
    evidence_summary: null,
    created_at: '2025-01-01T00:00:01Z',
    updated_at: '2025-01-01T00:00:01Z',
  },
  {
    id: 'g3',
    engagement_id: 'eng-1',
    title: '排查远程命令执行',
    vuln_class: 'RCE',
    status: 'BLOCKED',
    evidence_summary: null,
    created_at: '2025-01-01T00:00:02Z',
    updated_at: '2025-01-01T00:00:02Z',
  },
]
const constraints = [
  {
    id: 'c1',
    engagement_id: 'eng-1',
    effect: 'ALLOW',
    category: 'auth',
    content: '允许使用测试账号 auditor',
    enabled: true,
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
  },
  {
    id: 'c2',
    engagement_id: 'eng-1',
    effect: 'DENY',
    category: 'quota',
    content: '同一院校同系统同类型漏洞最多收录 3 个',
    enabled: true,
    created_at: '2025-01-01T00:00:01Z',
    updated_at: '2025-01-01T00:00:01Z',
  },
]
const scopeRules = [
  {
    id: 's1',
    engagement_id: 'eng-1',
    effect: 'DENY',
    match_type: 'DOMAIN_WILDCARD',
    pattern: '*.gov.cn',
    priority: 50,
    source: 'MANUAL',
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
  },
  {
    id: 's2',
    engagement_id: 'eng-1',
    effect: 'ALLOW',
    match_type: 'DOMAIN_WILDCARD',
    pattern: '*.example.edu.cn',
    priority: 10,
    source: 'AUTO',
    created_at: '2025-01-01T00:00:01Z',
    updated_at: '2025-01-01T00:00:01Z',
  },
]

const engagement = makeEngagement({
  id: 'eng-1',
  workspace_id: 'ws-1',
  name: '院校测绘任务',
  safety_policy: { auto_expand_scope: false },
})

function renderPanel() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <EngagementPlanningPanel engagementId="eng-1" engagement={engagement} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  engagementApi.listEngagementGoals.mockResolvedValue(goals)
  engagementApi.listEngagementConstraints.mockResolvedValue(constraints)
  engagementApi.listEngagementScopeRules.mockResolvedValue(scopeRules)
  engagementApi.createEngagementGoal.mockResolvedValue(goals[0])
  engagementApi.updateEngagementGoal.mockResolvedValue(goals[0])
  engagementApi.deleteEngagementGoal.mockResolvedValue({ id: 'g1', deleted: true })
  engagementApi.createEngagementConstraint.mockResolvedValue(constraints[0])
  engagementApi.updateEngagementConstraint.mockResolvedValue(constraints[0])
  engagementApi.deleteEngagementConstraint.mockResolvedValue({ id: 'c1', deleted: true })
  engagementApi.createEngagementScopeRule.mockResolvedValue(scopeRules[0])
  engagementApi.updateEngagementScopeRule.mockResolvedValue(scopeRules[0])
  engagementApi.deleteEngagementScopeRule.mockResolvedValue({ id: 's1', deleted: true })
  engagementApi.updateEngagement.mockResolvedValue(engagement)
})

describe('EngagementPlanningPanel 目标与约束面板', () => {
  it('展示目标状态、允许/禁止约束与任务级拦截/允许范围规则', async () => {
    renderPanel()
    const panel = await screen.findByTestId('engagement-planning-panel')

    expect(within(panel).getByText('目标管理')).toBeInTheDocument()
    expect(within(panel).getByText('操作约束')).toBeInTheDocument()
    expect(within(panel).getByText('任务级资产拦截 / 允许')).toBeInTheDocument()
    expect(within(panel).getByTestId('planning-revision-hint')).toHaveTextContent(
      '新增或修改将在下一轮规划生效；已完成任务新增目标将自动唤醒',
    )

    const goalRows = await screen.findAllByTestId('goal-row')
    expect(goalRows).toHaveLength(3)
    expect(within(goalRows[0]).getByText('验证订单 SQL 注入')).toBeInTheDocument()
    expect(within(goalRows[0]).getByText('SQLi')).toBeInTheDocument()
    expect(within(goalRows[0]).getByTestId('goal-status')).toHaveTextContent('进行中')
    expect(within(goalRows[1]).getByTestId('goal-status')).toHaveTextContent('已达成')
    expect(within(goalRows[2]).getByTestId('goal-status')).toHaveTextContent('已阻塞')
    expect(within(panel).getByText('同一院校同系统同类型漏洞最多收录 3 个')).toBeInTheDocument()

    const constraintRows = screen.getAllByTestId('constraint-row')
    expect(within(constraintRows[0]).getByText('允许')).toBeInTheDocument()
    expect(within(constraintRows[0]).getByText('认证')).toBeInTheDocument()
    expect(within(constraintRows[1]).getByText('禁止')).toBeInTheDocument()
    expect(within(constraintRows[1]).getByText('配额')).toBeInTheDocument()

    const scopeRows = screen.getAllByTestId('scope-rule-row')
    expect(within(scopeRows[0]).getByText('拦截')).toBeInTheDocument()
    expect(within(scopeRows[0]).getByText('*.gov.cn')).toBeInTheDocument()
    expect(within(scopeRows[0]).queryByText('自动')).not.toBeInTheDocument()
    expect(within(scopeRows[1]).getByText('允许')).toBeInTheDocument()
    expect(within(scopeRows[1]).getByText('自动')).toBeInTheDocument()
    expect(within(scopeRows[1]).getByText('*.example.edu.cn')).toBeInTheDocument()
  })

  it('支持开启自动扩展测绘范围并在提示中说明规划生效/唤醒规则', async () => {
    renderPanel()
    const toggle = await screen.findByRole('switch', { name: '自动扩展范围' })
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByText(/已完成任务新增目标将自动唤醒/)).toBeInTheDocument()
    expect(screen.getAllByText(/新增或修改将在下一轮规划生效/).length).toBeGreaterThan(0)
    fireEvent.click(toggle)
    await waitFor(() =>
      expect(engagementApi.updateEngagement).toHaveBeenCalledWith('eng-1', {
        safety_policy: expect.objectContaining({ auto_expand_scope: true }),
      }),
    )
  })

  it('支持目标快捷新增、行内编辑、删除', async () => {
    renderPanel()
    await screen.findAllByTestId('goal-row')

    fireEvent.change(screen.getByLabelText('新增最终目标'), {
      target: { value: '验证命令执行漏洞' },
    })
    fireEvent.change(screen.getByLabelText('漏洞类标签'), {
      target: { value: 'RCE' },
    })
    fireEvent.click(screen.getByRole('button', { name: '添加目标' }))
    await waitFor(() =>
      expect(engagementApi.createEngagementGoal).toHaveBeenCalledWith('eng-1', {
        title: '验证命令执行漏洞',
        vuln_class: 'RCE',
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: '编辑目标 验证订单 SQL 注入' }))
    fireEvent.change(screen.getByLabelText('编辑目标标题'), {
      target: { value: '验证订单 SQL 注入（已复现）' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: '编辑目标状态' }))
    fireEvent.click(screen.getByRole('option', { name: '已达成' }))
    fireEvent.click(screen.getByRole('button', { name: '保存目标' }))
    await waitFor(() =>
      expect(engagementApi.updateEngagementGoal).toHaveBeenCalledWith('eng-1', 'g1', {
        title: '验证订单 SQL 注入（已复现）',
        vuln_class: 'SQLi',
        status: 'ACHIEVED',
        evidence_summary: '待补证据',
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: '删除目标 确认后台越权写' }))
    await waitFor(() =>
      expect(engagementApi.deleteEngagementGoal).toHaveBeenCalledWith('eng-1', 'g2'),
    )
  })

  it('支持操作约束下拉选择允许/禁止新增、启停、编辑与删除', async () => {
    renderPanel()
    await screen.findAllByTestId('constraint-row')

    fireEvent.click(screen.getByRole('combobox', { name: '新增约束效果' }))
    fireEvent.click(screen.getByRole('option', { name: '禁止' }))
    fireEvent.click(screen.getByRole('combobox', { name: '新增约束类别' }))
    fireEvent.click(screen.getByRole('option', { name: '配额' }))
    fireEvent.change(screen.getByLabelText('约束内容'), {
      target: { value: '同一站点最多收录 5 个同类漏洞' },
    })
    fireEvent.click(screen.getByRole('button', { name: '添加约束' }))
    await waitFor(() =>
      expect(engagementApi.createEngagementConstraint).toHaveBeenCalledWith('eng-1', {
        effect: 'DENY',
        category: 'quota',
        content: '同一站点最多收录 5 个同类漏洞',
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: '停用约束 允许使用测试账号 auditor' }))
    await waitFor(() =>
      expect(engagementApi.updateEngagementConstraint).toHaveBeenCalledWith('eng-1', 'c1', {
        enabled: false,
      }),
    )

    fireEvent.click(
      screen.getByRole('button', { name: '编辑约束 同一院校同系统同类型漏洞最多收录 3 个' }),
    )
    fireEvent.change(screen.getByLabelText('编辑约束内容'), {
      target: { value: '同一院校同系统同类型漏洞最多收录 2 个' },
    })
    fireEvent.click(screen.getByRole('button', { name: '保存约束' }))
    await waitFor(() =>
      expect(engagementApi.updateEngagementConstraint).toHaveBeenCalledWith('eng-1', 'c2', {
        effect: 'DENY',
        category: 'quota',
        content: '同一院校同系统同类型漏洞最多收录 2 个',
      }),
    )

    fireEvent.click(
      screen.getByRole('button', { name: '删除约束 允许使用测试账号 auditor' }),
    )
    await waitFor(() =>
      expect(engagementApi.deleteEngagementConstraint).toHaveBeenCalledWith('eng-1', 'c1'),
    )
  })

  it('支持任务级拦截/允许规则快速新增、编辑与删除', async () => {
    renderPanel()
    await screen.findAllByTestId('scope-rule-row')

    fireEvent.click(screen.getByRole('combobox', { name: '新增范围规则效果' }))
    fireEvent.click(screen.getByRole('option', { name: '拦截' }))
    fireEvent.change(screen.getByLabelText('规则内容'), {
      target: { value: '.gov.cn' },
    })
    fireEvent.click(screen.getByRole('button', { name: '添加范围规则' }))
    await waitFor(() =>
      expect(engagementApi.createEngagementScopeRule).toHaveBeenCalledWith('eng-1', {
        effect: 'DENY',
        match_type: 'DOMAIN_WILDCARD',
        pattern: '.gov.cn',
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: '编辑范围规则 *.gov.cn' }))
    fireEvent.change(screen.getByLabelText('编辑规则内容'), {
      target: { value: '*.gov.cn.test' },
    })
    fireEvent.click(screen.getByRole('button', { name: '保存范围规则' }))
    await waitFor(() =>
      expect(engagementApi.updateEngagementScopeRule).toHaveBeenCalledWith('eng-1', 's1', {
        effect: 'DENY',
        match_type: 'DOMAIN_WILDCARD',
        pattern: '*.gov.cn.test',
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: '转为拦截 *.example.edu.cn' }))
    await waitFor(() =>
      expect(engagementApi.updateEngagementScopeRule).toHaveBeenCalledWith('eng-1', 's2', {
        effect: 'DENY',
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: '删除范围规则 *.example.edu.cn' }))
    await waitFor(() =>
      expect(engagementApi.deleteEngagementScopeRule).toHaveBeenCalledWith('eng-1', 's2'),
    )
  })
})
