import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  listPlaybooks: vi.fn(),
  getPlaybook: vi.fn(),
  updatePlaybook: vi.fn(),
  deletePlaybook: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/playbooks', () => api)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@/features/playbooks/PlaybookEditor', async () => {
  const { createElement } = await import('react')
  return {
    PlaybookEditor: ({ playbook }: { playbook: { id: string } }) =>
      createElement('div', { 'data-testid': 'playbook-editor' }, playbook.id),
  }
})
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

import type { PlaybookOut } from '@/api/types'
import { PlaybooksPage } from '@/features/playbooks/PlaybooksPage'
import { setAuthRole } from '@/test/fixtures'

function makePlaybook(index: number): PlaybookOut {
  const findingId = `f${String(index).padStart(7, '0')}rest-of-the-id`
  return {
    id: `pb-${index}`,
    workspace_id: 'ws-1',
    finding_id: findingId,
    format: 'NEMESIS_YAML',
    script_content: "version: '1'\nsteps: []\n",
    version: index,
    is_verified: index % 2 === 0,
    last_run_status: 'FIXED',
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-01T00:00:00Z',
  }
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <PlaybooksPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.deletePlaybook.mockResolvedValue(undefined)
  const rows = Array.from({ length: 22 }, (_, index) => makePlaybook(index + 1))
  api.listPlaybooks.mockResolvedValue(rows)
  api.getPlaybook.mockImplementation(async (id: string) =>
    rows.find((row) => row.id === id),
  )
})

describe('PlaybooksPage 列表操作与分页', () => {
  it('脚本列表使用等宽图标操作与底部标准分页栏', async () => {
    renderPage()
    await screen.findByText('漏洞 f0000001')
    expect(screen.getByText('20 条/页 · 第 1-20 条 / 共 22 条')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '编辑脚本 f0000001' })).toHaveClass('size-7', 'p-1.5')
    expect(screen.getByRole('button', { name: '删除脚本 f0000001' })).toHaveClass('size-7', 'p-1.5')

    fireEvent.click(screen.getByRole('button', { name: '下一页' }))
    expect(await screen.findByText('20 条/页 · 第 21-22 条 / 共 22 条')).toBeInTheDocument()
    expect(screen.getByText('漏洞 f0000021')).toBeInTheDocument()
    expect(screen.queryByText('漏洞 f0000001')).not.toBeInTheDocument()
  })

  it('点击行/编辑图标打开编辑器，删除脚本需要二次确认', async () => {
    renderPage()
    await screen.findByText('漏洞 f0000001')
    fireEvent.click(screen.getByRole('button', { name: '编辑脚本 f0000001' }))
    expect(await screen.findByTestId('playbook-editor')).toHaveTextContent('pb-1')

    fireEvent.click(screen.getByRole('button', { name: '删除脚本 f0000001' }))
    const dialog = await screen.findByRole('dialog', { name: '删除复测脚本' })
    expect(dialog).toHaveTextContent('f0000001')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(api.deletePlaybook).toHaveBeenCalledWith('pb-1'))
  })

  it('SECURITY_AUDITOR 不显示删除图标，保留打开编辑入口', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('漏洞 f0000001')
    expect(screen.queryByRole('button', { name: '删除脚本 f0000001' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '编辑脚本 f0000001' })).toBeInTheDocument()
  })
})
