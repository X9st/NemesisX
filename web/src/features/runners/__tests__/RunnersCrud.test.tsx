import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  listRunners: vi.fn(),
  updateRunner: vi.fn(),
  deleteRunner: vi.fn(),
  createRunnerToken: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/runners', () => api)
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
    }) => createElement('a', { className }, children),
  }
})

import type { RunnerOut } from '@/api/types'
import { RunnersPage } from '@/features/runners/RunnersPage'
import { setAuthRole } from '@/test/fixtures'

const offlineRunner: RunnerOut = {
  id: 'r-offline',
  workspace_id: 'ws-1',
  name: 'edge-offline',
  labels: { zone: 'intranet' },
  status: 'OFFLINE',
  online: false,
  metrics: {},
  last_heartbeat_at: null,
  created_at: '2025-01-01T00:00:00Z',
}

const onlineRunner: RunnerOut = {
  ...offlineRunner,
  id: 'r-online',
  name: 'edge-online',
  status: 'ONLINE',
  online: true,
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <RunnersPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.listRunners.mockResolvedValue([offlineRunner, onlineRunner])
  api.updateRunner.mockResolvedValue({ ...offlineRunner, name: 'edge-edited' })
  api.deleteRunner.mockResolvedValue(undefined)
})

describe('RunnersPage CRUD', () => {
  it('通过抽屉编辑离线节点名称与标签', async () => {
    renderPage()
    await screen.findByText('edge-offline')
    fireEvent.click(screen.getByRole('button', { name: '编辑节点 edge-offline' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑扫描节点' })
    const nameInput = within(drawer).getByLabelText('节点名称')
    expect(nameInput).toHaveValue('edge-offline')
    fireEvent.change(nameInput, { target: { value: 'edge-edited' } })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(api.updateRunner).toHaveBeenCalledWith(
        'r-offline',
        expect.objectContaining({ name: 'edge-edited', labels: { zone: 'intranet' } }),
      ),
    )
  })

  it('仅离线节点可移除且需要二次确认', async () => {
    renderPage()
    await screen.findByText('edge-offline')
    expect(screen.queryByRole('button', { name: '移除节点 edge-online' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '移除节点 edge-offline' }))
    const dialog = await screen.findByRole('dialog', { name: '移除扫描节点' })
    expect(dialog).toHaveTextContent('edge-offline')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认移除' }))
    await waitFor(() => expect(api.deleteRunner).toHaveBeenCalledWith('r-offline'))
  })

  it('SECURITY_AUDITOR 看不到编辑与移除按钮', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('edge-offline')
    expect(screen.queryByRole('button', { name: '编辑节点 edge-offline' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '移除节点 edge-offline' })).not.toBeInTheDocument()
  })
})
