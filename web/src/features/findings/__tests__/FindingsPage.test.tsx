import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const findingsApi = vi.hoisted(() => ({
  listFindings: vi.fn(),
  deleteFinding: vi.fn(),
  updateFinding: vi.fn(),
  updateFindingStatus: vi.fn(),
  listRetests: vi.fn(),
  createRetest: vi.fn(),
}))
const engagementsApi = vi.hoisted(() => ({ listEngagements: vi.fn() }))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/findings', () => findingsApi)
vi.mock('@/api/engagements', () => engagementsApi)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@tanstack/react-router', async () => {
  const { createElement } = await import('react')
  return {
    Link: ({
      children,
      className,
    }: {
      children?: import('react').ReactNode
      className?: string
    }) => createElement('a', { href: '#', className }, children),
  }
})

import { FindingsPage } from '@/features/findings/FindingsPage'
import { makeFinding, setAuthRole } from '@/test/fixtures'

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <FindingsPage />
    </QueryClientProvider>,
  )
}

function makeRows(count: number) {
  return Array.from({ length: count }, (_, index) =>
    makeFinding({
      id: `finding-${index + 1}`,
      title: `漏洞 ${String(index + 1).padStart(2, '0')}`,
      updated_at: `2025-01-${String((index % 28) + 1).padStart(2, '0')}T00:00:00Z`,
    }),
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  engagementsApi.listEngagements.mockResolvedValue([])
  findingsApi.listFindings.mockResolvedValue(makeRows(22))
  findingsApi.deleteFinding.mockResolvedValue(undefined)
  findingsApi.updateFinding.mockResolvedValue(makeFinding({ title: '更新后的漏洞' }))
  findingsApi.listRetests.mockResolvedValue([])
})

describe('FindingsPage 列表与统一操作列', () => {
  it('表格展示底部标准分页并支持翻页', async () => {
    renderPage()
    await screen.findByText('漏洞 01')
    expect(screen.getByText('20 条/页 · 第 1-20 条 / 共 22 条')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '上一页' })).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: '下一页' }))
    expect(await screen.findByText('20 条/页 · 第 21-22 条 / 共 22 条')).toBeInTheDocument()
    expect(screen.getByText('漏洞 21')).toBeInTheDocument()
    expect(screen.queryByText('漏洞 01')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下一页' })).toBeDisabled()
  })

  it('操作列为等宽图标按钮，支持编辑抽屉与删除确认', async () => {
    findingsApi.listFindings.mockResolvedValue(makeRows(2))
    renderPage()
    await screen.findByText('漏洞 01')
    expect(screen.getByRole('button', { name: '查看漏洞 漏洞 01' })).toHaveClass('size-8')
    expect(screen.getByRole('button', { name: '编辑 漏洞 01' })).toHaveClass('size-8')
    expect(screen.getByRole('button', { name: '删除 漏洞 01' })).toHaveClass('size-8')

    fireEvent.click(screen.getByRole('button', { name: '编辑 漏洞 01' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑漏洞信息' })
    expect(within(drawer).getByLabelText('漏洞标题')).toHaveValue('漏洞 01')
    fireEvent.click(within(drawer).getByRole('button', { name: '取消' }))

    fireEvent.click(screen.getByRole('button', { name: '删除 漏洞 01' }))
    const dialog = await screen.findByRole('dialog', { name: '删除漏洞' })
    expect(dialog).toHaveTextContent('漏洞 01')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(findingsApi.deleteFinding).toHaveBeenCalledWith('finding-1'))
  })

  it('SECURITY_AUDITOR 隐藏编辑与删除按钮，保留查看入口', async () => {
    setAuthRole('SECURITY_AUDITOR')
    findingsApi.listFindings.mockResolvedValue(makeRows(1))
    renderPage()
    await screen.findByText('漏洞 01')
    expect(screen.getByRole('button', { name: '查看漏洞 漏洞 01' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '编辑 漏洞 01' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除 漏洞 01' })).not.toBeInTheDocument()
  })
})
