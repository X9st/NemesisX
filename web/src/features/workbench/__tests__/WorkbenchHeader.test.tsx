import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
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
  const props: Parameters<typeof WorkbenchHeader>[0] = {
    engagement: makeEngagement({ id: 'eng-1', name: '订单评估', status: 'RUNNING' }),
    status: 'RUNNING',
    branches: ['main', 'bypass'],
    branchFilter: 'all',
    onBranchFilterChange: vi.fn(),
    viewMode: 'conversation',
    onViewModeChange,
    connection: 'live',
    outcome: { assets: 3, findings: 2, traffic: 5, dangerFindings: true },
    onOpenFindings,
    onOpenTraffic,
    onUpdated: vi.fn(),
    ...overrides,
  }
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={queryClient}>
      <WorkbenchHeader {...props} />
    </QueryClientProvider>,
  )
  return { onViewModeChange, onOpenFindings, onOpenTraffic }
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
})
