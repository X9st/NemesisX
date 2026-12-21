import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  queryAssets: vi.fn(),
  createAsset: vi.fn(),
  updateAsset: vi.fn(),
  deleteAsset: vi.fn(),
  bulkDeleteAssets: vi.fn(),
  getAsset: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))
const findingsApi = vi.hoisted(() => ({ listFindings: vi.fn() }))

vi.mock('@/api/assets', () => api)
vi.mock('@/api/findings', () => findingsApi)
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

import type { AssetOut } from '@/api/types'
import { AssetsPage } from '@/features/assets/AssetsPage'
import { setAuthRole } from '@/test/fixtures'

const assetA: AssetOut = {
  id: 'asset-1',
  workspace_id: 'ws-1',
  asset_type: 'WEB_APP',
  identifier: 'https://a.example',
  normalized_host: 'a.example',
  port: null,
  tech_stack: ['nginx'],
  tags: ['prod'],
  custom_attrs: {},
  source: 'MANUAL',
  external_ref_id: null,
  risk_score: 5,
  last_seen_at: null,
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
}

const assetB: AssetOut = {
  ...assetA,
  id: 'asset-2',
  identifier: 'https://b.example',
  normalized_host: 'b.example',
  risk_score: 8,
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <AssetsPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.queryAssets.mockResolvedValue({
    items: [assetA, assetB],
    aggregates: {
      total: 2,
      by_type: { WEB_APP: 2 },
      by_source: { MANUAL: 2 },
      max_risk: 8,
      avg_risk: 6.5,
    },
  })
  api.updateAsset.mockResolvedValue({ ...assetA, risk_score: 9.9 })
  api.deleteAsset.mockResolvedValue(undefined)
  api.bulkDeleteAssets.mockResolvedValue({ deleted: 1, ids: ['asset-1'] })
  findingsApi.listFindings.mockResolvedValue([
    {
      id: 'finding-9',
      workspace_id: 'ws-1',
      engagement_id: 'eng-1',
      asset_id: 'asset-1',
      checkpoint_node_id: null,
      fingerprint: 'fp-9',
      title: '资产关联的越权漏洞',
      vuln_class: 'IDOR',
      severity: 'HIGH',
      cvss_score: 8.0,
      status: 'CONFIRMED',
      description_md: null,
      remediation_md: null,
      report_md: null,
      evidence_request: null,
      created_at: '2025-01-01T00:00:00Z',
      updated_at: '2025-01-01T00:00:00Z',
    },
  ])
})

describe('AssetsPage CRUD', () => {
  it('编辑资产通过抽屉回填并提交 PATCH', async () => {
    renderPage()
    await screen.findByText('https://a.example')
    fireEvent.click(screen.getByRole('button', { name: '编辑 https://a.example' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑资产' })
    expect(within(drawer).getByLabelText('资产标识')).toHaveValue('https://a.example')
    expect(within(drawer).getByLabelText('资产类型')).toHaveValue('WEB_APP')
    fireEvent.change(within(drawer).getByLabelText('风险评分（0–10）'), {
      target: { value: '9.9' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(api.updateAsset).toHaveBeenCalledWith(
        'ws-1',
        'asset-1',
        expect.objectContaining({
          identifier: 'https://a.example',
          asset_type: 'WEB_APP',
          risk_score: 9.9,
          tech_stack: ['nginx'],
          tags: ['prod'],
        }),
      ),
    )
  })

  it('单条删除资产需要二次确认', async () => {
    renderPage()
    await screen.findByText('https://a.example')
    fireEvent.click(screen.getByRole('button', { name: '删除 https://a.example' }))
    const dialog = await screen.findByRole('dialog', { name: '删除资产' })
    expect(dialog).toHaveTextContent('https://a.example')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(api.deleteAsset).toHaveBeenCalledWith('ws-1', 'asset-1'))
  })

  it('勾选资产后可批量删除', async () => {
    renderPage()
    await screen.findByText('https://a.example')
    fireEvent.click(screen.getByLabelText('选择资产 https://a.example'))
    fireEvent.click(screen.getByRole('button', { name: '批量删除（1）' }))
    const dialog = await screen.findByRole('dialog', { name: '批量删除资产' })
    expect(dialog).toHaveTextContent('https://a.example')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除（1）' }))
    await waitFor(() =>
      expect(api.bulkDeleteAssets).toHaveBeenCalledWith('ws-1', { asset_ids: ['asset-1'] }),
    )
  })

  it('SECURITY_AUDITOR 看不到勾选框与编辑/删除按钮', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('https://a.example')
    expect(screen.queryByLabelText('选择全部资产')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '编辑 https://a.example' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除 https://a.example' })).not.toBeInTheDocument()
  })

  it('点击资产行打开宽右侧详情抽屉并展示关联漏洞', async () => {
    renderPage()
    await screen.findByText('https://a.example')
    fireEvent.click(screen.getByText('https://a.example'))
    const drawer = await screen.findByRole('dialog', { name: 'https://a.example' })
    expect(drawer).toHaveTextContent('资产信息')
    expect(await within(drawer).findByText('资产关联的越权漏洞')).toBeInTheDocument()
    expect(within(drawer).getByText('关联漏洞')).toBeInTheDocument()
    expect(within(drawer).getByRole('button', { name: '编辑资产' })).toBeInTheDocument()
  })

})