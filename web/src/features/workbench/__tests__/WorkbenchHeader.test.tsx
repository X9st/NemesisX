import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  controlEngagement: vi.fn(),
  downloadEngagementArchive: vi.fn(),
  updateEngagement: vi.fn(),
}))
vi.mock('@/api/engagements', () => api)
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
  }
})

import { WorkbenchHeader } from '@/features/workbench/components/WorkbenchHeader'
import { makeEngagement, setAuthRole } from '@/test/fixtures'

function renderHeader(overrides: Partial<Parameters<typeof WorkbenchHeader>[0]> = {}) {
  const onViewModeChange = vi.fn()
  const onOpenFindings = vi.fn()
  const onOpenTraffic = vi.fn()
  const onOpenDetails = vi.fn()
  const props: Parameters<typeof WorkbenchHeader>[0] = {
    engagement: makeEngagement({ id: 'eng-1', name: '订单评估', status: 'RUNNING' }),
    status: 'RUNNING',
    viewMode: 'conversation',
    onViewModeChange,
    connection: 'live',
    outcome: { assets: 3, findings: 2, traffic: 5, dangerFindings: true },
    onOpenFindings,
    onOpenTraffic,
    onOpenDetails,
    onUpdated: vi.fn(),
    ...overrides,
  }
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <WorkbenchHeader {...props} />
    </QueryClientProvider>,
  )
  return { ...view, onViewModeChange, onOpenFindings, onOpenTraffic, onOpenDetails }
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
})

describe('WorkbenchHeader 双视图切换与战果胶囊', () => {
  it('默认对话流并显示拓扑画布切换按钮，切换时回调目标模式', () => {
    const { onViewModeChange } = renderHeader()
    const conversation = screen.getByRole('button', { name: '对话流' })
    const graph = screen.getByRole('button', { name: '拓扑画布' })
    expect(conversation).toHaveAttribute('aria-pressed', 'true')
    expect(graph).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByRole('button', { name: /时间线/ })).not.toBeInTheDocument()

    fireEvent.click(graph)
    expect(onViewModeChange).toHaveBeenCalledWith('graph')
  })

  it('顶栏不展示路径下拉框，标题右侧提供任务详情入口', () => {
    const { onOpenDetails } = renderHeader()
    expect(screen.queryByLabelText('按探索路径过滤')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    const detailsButton = screen.getByRole('button', { name: '查看任务详情与配置' })
    expect(detailsButton).toHaveAttribute('title', '任务详情与配置')
    fireEvent.click(detailsButton)
    expect(onOpenDetails).toHaveBeenCalledTimes(1)
  })

  it('展示资产/漏洞/流量胶囊，漏洞含高危红点并触发大纲与流量联动', () => {
    const { onOpenFindings, onOpenTraffic } = renderHeader()
    const group = screen.getByRole('group', { name: '任务战果' })
    expect(group).toHaveTextContent('资产 3')
    expect(group).toHaveTextContent('漏洞 2')
    expect(group).toHaveTextContent('流量 5')
    expect(within(group).getByTitle('存在高危或严重漏洞')).toBeInTheDocument()

    fireEvent.click(within(group).getByRole('button', { name: /漏洞/ }))
    expect(onOpenFindings).toHaveBeenCalledTimes(1)
    fireEvent.click(within(group).getByRole('button', { name: /流量/ }))
    expect(onOpenTraffic).toHaveBeenCalledTimes(1)
  })

  it('无高危或严重漏洞时不显示红点', () => {
    renderHeader({
      outcome: { assets: 0, findings: 1, traffic: 0, dangerFindings: false },
    })
    const group = screen.getByRole('group', { name: '任务战果' })
    expect(within(group).queryByTitle('存在高危或严重漏洞')).not.toBeInTheDocument()
  })

  it('按任务状态展示主操作按钮：启动任务 / 暂停任务 / 继续执行 / 重试继续', async () => {
    api.controlEngagement.mockResolvedValue(makeEngagement({ id: 'eng-1' }))
    const { unmount } = renderHeader({ status: 'DRAFT' })
    const start = screen.getByRole('button', { name: '启动任务' })
    fireEvent.click(start)
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'start'))
    unmount()

    api.controlEngagement.mockClear()
    const running = renderHeader({ status: 'RUNNING' })
    fireEvent.click(screen.getByRole('button', { name: '暂停任务' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'pause'))
    running.unmount()

    api.controlEngagement.mockClear()
    const paused = renderHeader({ status: 'PAUSED' })
    fireEvent.click(screen.getByRole('button', { name: '继续执行' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'resume'))
    paused.unmount()

    api.controlEngagement.mockClear()
    const failed = renderHeader({
      status: 'FAILED',
      engagement: makeEngagement({
        id: 'eng-1',
        name: '订单评估',
        status: 'FAILED',
        terminal_reason: 'INVALID_AGENT_OUTPUT',
      }),
    })
    fireEvent.click(screen.getByRole('button', { name: '重试 / 继续' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'resume'))
    failed.unmount()

    api.controlEngagement.mockClear()
    renderHeader({ status: 'CANCELLED' })
    fireEvent.click(screen.getByRole('button', { name: '重试 / 继续' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'resume'))
  })

  it('移除标题下方解释文案，改为模式标签悬停提示', () => {
    renderHeader({
      engagement: makeEngagement({
        id: 'eng-1',
        name: '订单评估',
        status: 'RUNNING',
        operation_mode: 'ACTIVE_VERIFY',
      }),
    })
    expect(screen.queryByText(/安全护栏模式：/)).not.toBeInTheDocument()
    expect(screen.getByText('允许漏洞验证')).toHaveAttribute(
      'title',
      '安全护栏模式：允许漏洞验证 · 所有出站请求都会经过安全护栏校验与记录',
    )
  })

  it('COMPLETED 状态不再显示主操作按钮', () => {
    renderHeader({ status: 'COMPLETED' })
    expect(screen.queryByRole('button', { name: '启动任务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '暂停任务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '继续执行' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '重试 / 继续' })).not.toBeInTheDocument()
  })

  it('单行 h-12 工具栏：紧凑 Token 用量、呼吸连接圆点、结束原因收入状态提示', () => {
    const { container } = renderHeader({
      status: 'COMPLETED',
      engagement: makeEngagement({
        id: 'eng-1',
        name: '订单评估',
        status: 'COMPLETED',
        terminal_reason: 'TOKEN_BUDGET_EXCEEDED',
        token_usage: {
          prompt_tokens: 88000,
          cached_tokens: 40000,
          completion_tokens: 20000,
          total_tokens: 108000,
        },
      }),
    })
    const header = container.querySelector('header')
    expect(header).toHaveClass('h-12')
    expect(header).toHaveClass('items-center')
    expect(screen.getByRole('group', { name: '任务战果' })).toHaveTextContent(
      '入 88K · 缓 40K · 出 20K',
    )
    expect(screen.getByTitle('结束原因：Token 预算已用尽')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '解除限制并继续' })).toHaveClass(
      'bg-slate-900',
      'text-white',
    )
    const dot = screen.getByRole('status', { name: '实时事件 · 实时同步' })
    expect(dot).toHaveAttribute('title', '实时事件 · 实时同步')
    expect(dot).toHaveClass('animate-pulse')
    expect(screen.queryByText('实时事件 · 实时同步')).not.toBeInTheDocument()
  })

  it('Token 预算耗尽后主操作按钮为「解除限制并继续」，提交 token_budget=0 的 resume', async () => {
    api.controlEngagement.mockResolvedValue(makeEngagement({ id: 'eng-1', status: 'COMPLETED' }))
    renderHeader({
      status: 'COMPLETED',
      engagement: makeEngagement({
        id: 'eng-1',
        name: '订单评估',
        status: 'COMPLETED',
        terminal_reason: 'TOKEN_BUDGET_EXCEEDED',
        token_usage: { total_tokens: 108000 },
      }),
    })
    fireEvent.click(screen.getByRole('button', { name: '解除限制并继续' }))
    await waitFor(() =>
      expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'resume', { tokenBudget: 0 }),
    )
  })

  it('Token 预算耗尽别名 TOKEN_BUDGET_EXHAUSTED 同样展示解除限制并继续', async () => {
    api.controlEngagement.mockResolvedValue(makeEngagement({ id: 'eng-1', status: 'COMPLETED' }))
    renderHeader({
      status: 'COMPLETED',
      engagement: makeEngagement({
        id: 'eng-1',
        name: '订单评估',
        status: 'COMPLETED',
        terminal_reason: 'TOKEN_BUDGET_EXHAUSTED',
      }),
    })
    fireEvent.click(screen.getByRole('button', { name: '解除限制并继续' }))
    await waitFor(() =>
      expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'resume', { tokenBudget: 0 }),
    )
  })

  it('终态任务顶栏提供归档/取消归档入口并调用控制接口', async () => {
    api.controlEngagement.mockResolvedValue(makeEngagement({ id: 'eng-1', status: 'CANCELLED' }))
    const { unmount } = renderHeader({ status: 'CANCELLED' })
    fireEvent.click(screen.getByRole('button', { name: '归档任务' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'archive'))
    unmount()

    api.controlEngagement.mockClear()
    renderHeader({
      status: 'ARCHIVED',
      engagement: makeEngagement({ id: 'eng-1', name: '订单评估', status: 'ARCHIVED' }),
    })
    fireEvent.click(screen.getByRole('button', { name: '取消归档任务' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'unarchive'))
  })

})
