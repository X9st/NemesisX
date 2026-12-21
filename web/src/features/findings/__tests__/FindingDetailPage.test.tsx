import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const navigateMock = vi.hoisted(() => vi.fn())
const paramsState = vi.hoisted(() => ({ findingId: 'finding-1' }))
const findingsApi = vi.hoisted(() => ({
  listFindings: vi.fn(),
  listRetests: vi.fn(),
  createRetest: vi.fn(),
  updateFindingStatus: vi.fn(),
  deleteFinding: vi.fn(),
  updateFinding: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/findings', () => findingsApi)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@tanstack/react-router', async () => {
  const { createElement } = await import('react')
  return {
    Link: ({
      children,
      to,
      params,
      className,
    }: {
      children?: import('react').ReactNode
      to?: string
      params?: Record<string, string>
      className?: string
    }) => {
      let href = typeof to === 'string' ? to : '#'
      for (const [key, value] of Object.entries(params ?? {})) {
        href = href.replace(`$${key}`, value)
      }
      return createElement('a', { href, className }, children)
    },
    useNavigate: () => navigateMock,
    useParams: () => paramsState,
  }
})

import { FindingDetailPage } from '@/features/findings/FindingDetailPage'
import { makeFinding, setAuthRole } from '@/test/fixtures'

const REPORT = `## 漏洞描述
订单查询接口存在 SQL 注入漏洞，参数 \`id\` 可被拼接注入。

## 前置条件
无需登录，攻击者可匿名访问目标接口。

## 复现步骤
1. 将下方请求粘贴到 Burp Suite Repeater 并发送。

\`\`\`http
POST /api/orders HTTP/1.1
Host: target.example

{"id":"1'"}
\`\`\`

## 危害
攻击者可读取数据库敏感数据。

## 修复与建议
使用参数化查询。`

const finding = makeFinding({
  id: 'finding-1',
  engagement_id: 'eng-1',
  title: '订单查询接口存在 SQL 注入',
  report_md: REPORT,
})

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <FindingDetailPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  navigateMock.mockReset()
  paramsState.findingId = 'finding-1'
  setAuthRole('WORKSPACE_OWNER')
  findingsApi.listFindings.mockResolvedValue([finding])
  findingsApi.listRetests.mockResolvedValue([])
})

describe('FindingDetailPage 独立漏洞详情页', () => {
  it('展示返回按钮、关联任务跳转与完整五段式漏洞报告及复制按钮', async () => {
    renderPage()
    const report = await screen.findByTestId('finding-report')
    expect(screen.getByRole('heading', { name: '订单查询接口存在 SQL 注入' })).toBeInTheDocument()
    for (const heading of ['漏洞描述', '前置条件', '复现步骤', '危害', '修复与建议']) {
      expect(within(report).getByRole('heading', { name: heading })).toBeInTheDocument()
    }
    expect(within(report).getByTestId('markdown-code-block')).toBeInTheDocument()
    expect(within(report).getByRole('button', { name: '复制代码' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '标记为已确认' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'PoC 脚本复测' })).toBeInTheDocument()
    const related = screen.getByRole('link', { name: /查看关联任务/ })
    expect(related).toHaveAttribute('href', '/engagements/eng-1')

    fireEvent.click(screen.getByRole('button', { name: /返回漏洞中心/ }))
    expect(navigateMock).toHaveBeenCalledWith({ to: '/findings' })
  })

  it('状态流转与复测操作在独立详情页内正常工作', async () => {
    findingsApi.listRetests.mockResolvedValue([])
    findingsApi.updateFindingStatus.mockResolvedValue(makeFinding({ status: 'CONFIRMED' }))
    findingsApi.createRetest.mockResolvedValue({
      id: 'retest-1',
      finding_id: 'finding-1',
      playbook_id: null,
      execution_mode: 'DETERMINISTIC_PLAYBOOK',
      result: 'STILL_VULNERABLE',
      token_cost: 0,
      evidence_capsule_id: null,
      triggered_by_user_id: 'user-1',
      created_at: '2025-01-02T00:00:00Z',
      reason: '复测确认漏洞仍存在',
      replay: null,
    })
    renderPage()
    await screen.findByTestId('finding-report')
    fireEvent.click(screen.getByRole('button', { name: '标记为已确认' }))
    await waitFor(() =>
      expect(findingsApi.updateFindingStatus).toHaveBeenCalledWith('finding-1', 'CONFIRMED'),
    )
    fireEvent.click(screen.getByRole('button', { name: 'PoC 脚本复测' }))
    await waitFor(() =>
      expect(findingsApi.createRetest).toHaveBeenCalledWith('finding-1', { mode: 'deterministic' }),
    )
    expect(await screen.findByTestId('retest-result')).toHaveTextContent('复测确认漏洞仍存在')
  })

  it('漏洞不存在时展示空状态并仍可返回列表', async () => {
    findingsApi.listFindings.mockResolvedValue([])
    renderPage()
    expect(await screen.findByText('未找到该漏洞')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /返回漏洞中心/ }))
    expect(navigateMock).toHaveBeenCalledWith({ to: '/findings' })
  })
})
