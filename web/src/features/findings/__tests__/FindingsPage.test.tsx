import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const findingsApi = vi.hoisted(() => ({
  listFindings: vi.fn(),
  deleteFinding: vi.fn(),
  updateFinding: vi.fn(),
  updateFindingStatus: vi.fn(),
  listRetests: vi.fn(),
  createRetest: vi.fn(),
}))
const engagementsApi = vi.hoisted(() => ({ listEngagements: vi.fn() }))
const assetsApi = vi.hoisted(() => ({ queryAssets: vi.fn() }))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))
const navigateMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/findings', () => findingsApi)
vi.mock('@/api/engagements', () => engagementsApi)
vi.mock('@/api/assets', () => assetsApi)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@tanstack/react-router', async () => {
  const { createElement } = await import('react')
  return {
    Link: ({
      children,
      className,
      title,
      onClick,
    }: {
      children?: import('react').ReactNode
      className?: string
      title?: string
      onClick?: (event: import('react').MouseEvent) => void
    }) => createElement('a', { href: '#', className, title, onClick }, children),
    useNavigate: () => navigateMock,
  }
})

import type { AssetOut, RetestOut } from '@/api/types'
import { FindingsPage } from '@/features/findings/FindingsPage'
import { selectOption, selectWithin } from '@/test/select'
import { makeEngagement, makeFinding, setAuthRole } from '@/test/fixtures'

const assetA: AssetOut = {
  id: 'asset-1',
  workspace_id: 'ws-1',
  asset_type: 'WEB_APP',
  identifier: 'https://target.example',
  normalized_host: 'target.example',
  port: null,
  tech_stack: ['nginx'],
  tags: ['prod'],
  custom_attrs: {},
  source: 'DISCOVERED',
  external_ref_id: null,
  risk_score: 6,
  last_seen_at: null,
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
}

const assetB: AssetOut = {
  ...assetA,
  id: 'asset-2',
  identifier: 'https://pay.example',
  normalized_host: 'pay.example',
}

const engagementA = makeEngagement({ id: 'eng-1', name: '订单系统评估' })
const engagementB = makeEngagement({ id: 'eng-2', name: '支付系统评估' })

const retest: RetestOut = {
  id: 'retest-1',
  finding_id: 'f-1',
  playbook_id: null,
  execution_mode: 'AI_ADAPTIVE_FALLBACK',
  result: 'STILL_VULNERABLE',
  token_cost: 12,
  evidence_capsule_id: null,
  triggered_by_user_id: 'user-1',
  created_at: '2025-01-02T00:00:00Z',
  reason: '漏洞仍可复现',
  replay: null,
}

function makeFindings() {
  return [
    makeFinding({
      id: 'f-1',
      title: '订单查询 SQL 注入',
      vuln_class: 'SQLI',
      severity: 'CRITICAL',
      status: 'TRIAGING',
      engagement_id: 'eng-1',
      asset_id: 'asset-1',
      evidence_count: 2,
      description_md: '## 概述\n\n订单 id 参数可直接拼接 UNION 查询。',
      updated_at: '2025-01-05T00:00:00Z',
    }),
    makeFinding({
      id: 'f-2',
      title: '支付回调越权确认',
      vuln_class: 'IDOR',
      severity: 'HIGH',
      status: 'CONFIRMED',
      engagement_id: 'eng-2',
      asset_id: 'asset-2',
      evidence_count: 0,
      description_md: '未校验订单归属即可确认支付状态。',
      updated_at: '2025-01-04T00:00:00Z',
    }),
    makeFinding({
      id: 'f-3',
      title: '后台接口缺少 CSRF 校验',
      vuln_class: 'CSRF',
      severity: 'HIGH',
      status: 'TRIAGING',
      engagement_id: 'eng-1',
      asset_id: 'asset-2',
      evidence_count: 1,
      description_md: '关键操作缺少一次性令牌。',
      updated_at: '2025-01-03T00:00:00Z',
    }),
    makeFinding({
      id: 'f-4',
      title: '用户信息接口返回敏感字段',
      vuln_class: 'INFO_DISCLOSURE',
      severity: 'MEDIUM',
      status: 'FIXED',
      engagement_id: 'eng-2',
      asset_id: 'asset-1',
      evidence_count: 0,
      description_md: '响应包含内部手机号与邮箱字段。',
      updated_at: '2025-01-02T00:00:00Z',
    }),
    makeFinding({
      id: 'f-5',
      title: '静态资源缺少安全响应头',
      vuln_class: 'INFO_DISCLOSURE',
      severity: 'LOW',
      status: 'CONFIRMED',
      engagement_id: 'eng-1',
      asset_id: 'asset-1',
      evidence_count: 3,
      description_md: '未设置 CSP 与 HSTS 响应头。',
      updated_at: '2025-01-01T00:00:00Z',
    }),
  ]
}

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

beforeEach(() => {
  vi.clearAllMocks()
  navigateMock.mockReset()
  setAuthRole('WORKSPACE_OWNER')
  engagementsApi.listEngagements.mockResolvedValue([engagementA, engagementB])
  assetsApi.queryAssets.mockResolvedValue({
    items: [assetA, assetB],
    aggregates: {
      total: 2,
      by_type: { WEB_APP: 2 },
      by_source: { DISCOVERED: 2 },
      max_risk: 6,
      avg_risk: 6,
    },
  })
  findingsApi.listFindings.mockResolvedValue(makeFindings())
  findingsApi.deleteFinding.mockResolvedValue(undefined)
  findingsApi.updateFinding.mockResolvedValue(makeFindings()[0])
  findingsApi.updateFindingStatus.mockResolvedValue(makeFindings()[0])
  findingsApi.createRetest.mockResolvedValue(retest)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('FindingsPage 漏洞中心', () => {
  it('展示 6 格统计卡片与全宽宽松表格列，点击卡片联动过滤', async () => {
    renderPage()
    await screen.findByText('订单查询 SQL 注入')

    const cards = {
      total: screen.getByRole('button', { name: '发现总数 5' }),
      pending: screen.getByRole('button', { name: '待处理 2' }),
      critical: screen.getByRole('button', { name: '严重 1' }),
      high: screen.getByRole('button', { name: '高危 2' }),
      medium: screen.getByRole('button', { name: '中危 1' }),
      low: screen.getByRole('button', { name: '低危 1' }),
    }
    expect(cards.total).toHaveAttribute('aria-pressed', 'true')

    for (const label of ['严重度', '漏洞名称', '资产', '状态', '所属任务', '时间', '操作']) {
      expect(screen.getByRole('columnheader', { name: label })).toBeInTheDocument()
    }
    const firstRow = screen.getAllByTestId('finding-row')[0]
    expect(within(firstRow).getByText('订单查询 SQL 注入')).toHaveClass('font-semibold')
    expect(firstRow).toHaveTextContent('流量证据 2 条')
    expect(firstRow).toHaveTextContent('https://target.example')
    expect(firstRow).toHaveTextContent('订单系统评估')

    fireEvent.click(cards.critical)
    expect(cards.critical).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('订单查询 SQL 注入')).toBeInTheDocument()
    expect(screen.queryByText('支付回调越权确认')).not.toBeInTheDocument()

    fireEvent.click(cards.critical)
    expect(await screen.findByText('支付回调越权确认')).toBeInTheDocument()

    fireEvent.click(cards.pending)
    expect(screen.getByText('订单查询 SQL 注入')).toBeInTheDocument()
    expect(screen.getByText('后台接口缺少 CSRF 校验')).toBeInTheDocument()
    expect(screen.queryByText('支付回调越权确认')).not.toBeInTheDocument()
  })

  it('筛选栏支持搜索、严重度胶囊、状态下拉、类型下拉、任务下拉与导出', async () => {
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: vi.fn(() => 'blob:findings'),
      revokeObjectURL: vi.fn(),
    })
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined)
    renderPage()
    await screen.findByText('订单查询 SQL 注入')

    const search = screen.getByRole('searchbox', { name: '搜索漏洞' })
    fireEvent.change(search, { target: { value: '支付回调' } })
    expect(screen.getByText('支付回调越权确认')).toBeInTheDocument()
    expect(screen.queryByText('订单查询 SQL 注入')).not.toBeInTheDocument()
    fireEvent.change(search, { target: { value: '' } })

    fireEvent.click(screen.getByRole('button', { name: '高危' }))
    expect(screen.getByText('支付回调越权确认')).toBeInTheDocument()
    expect(screen.getByText('后台接口缺少 CSRF 校验')).toBeInTheDocument()
    expect(screen.queryByText('订单查询 SQL 注入')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '全部' }))

    selectOption(screen.getByRole('combobox', { name: '按状态过滤' }), '待确认')
    expect(screen.getByText('订单查询 SQL 注入')).toBeInTheDocument()
    expect(screen.queryByText('支付回调越权确认')).not.toBeInTheDocument()
    selectOption(screen.getByRole('combobox', { name: '按状态过滤' }), '全部状态')

    selectOption(screen.getByRole('combobox', { name: '按漏洞类型过滤' }), 'SQL 注入')
    expect(screen.getByText('订单查询 SQL 注入')).toBeInTheDocument()
    expect(screen.queryByText('支付回调越权确认')).not.toBeInTheDocument()
    selectOption(screen.getByRole('combobox', { name: '按漏洞类型过滤' }), '全部类型')

    selectOption(screen.getByRole('combobox', { name: '按渗透任务过滤' }), '支付系统评估')
    expect(screen.getByText('支付回调越权确认')).toBeInTheDocument()
    expect(screen.queryByText('订单查询 SQL 注入')).not.toBeInTheDocument()
    selectOption(screen.getByRole('combobox', { name: '按渗透任务过滤' }), '全部任务')

    selectOption(screen.getByRole('combobox', { name: '排序方式' }), '按更新时间')
    expect(screen.getAllByTestId('finding-row')[0]).toHaveTextContent('订单查询 SQL 注入')

    fireEvent.click(screen.getByRole('button', { name: '导出漏洞' }))
    expect(toastMock.toast.success).toHaveBeenCalledWith('已导出 5 条漏洞')
    expect(clickSpy).toHaveBeenCalled()
    clickSpy.mockRestore()
  })

  it('分段视图切换支持按任务分组与按资产分组', async () => {
    renderPage()
    await screen.findByText('订单查询 SQL 注入')

    fireEvent.click(screen.getByRole('button', { name: '按任务分组' }))
    expect(
      screen.getByRole('region', { name: '任务分组 订单系统评估' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('region', { name: '任务分组 支付系统评估' }),
    ).toBeInTheDocument()
    expect(screen.getAllByTestId('finding-row')).toHaveLength(5)

    fireEvent.click(screen.getByRole('button', { name: '按资产' }))
    expect(
      screen.getByRole('region', { name: '资产分组 https://target.example' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('region', { name: '资产分组 https://pay.example' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '按资产' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('支持行内状态修改、复测、深入详情与删除确认', async () => {
    renderPage()
    await screen.findByText('订单查询 SQL 注入')
    const row = screen.getAllByTestId('finding-row')[0]

    selectWithin(row, '更新状态 订单查询 SQL 注入', '已确认')
    await waitFor(() =>
      expect(findingsApi.updateFindingStatus).toHaveBeenCalledWith('f-1', 'CONFIRMED'),
    )

    fireEvent.click(within(row).getByRole('button', { name: '复测 订单查询 SQL 注入' }))
    await waitFor(() =>
      expect(findingsApi.createRetest).toHaveBeenCalledWith('f-1', { mode: 'auto' }),
    )

    fireEvent.click(within(row).getByRole('button', { name: '深入 订单查询 SQL 注入' }))
    expect(navigateMock).toHaveBeenCalledWith({
      to: '/findings/$findingId',
      params: { findingId: 'f-1' },
    })
    navigateMock.mockClear()

    fireEvent.click(screen.getByText('支付回调越权确认'))
    expect(navigateMock).toHaveBeenCalledWith({
      to: '/findings/$findingId',
      params: { findingId: 'f-2' },
    })

    fireEvent.click(within(row).getByRole('button', { name: '删除 订单查询 SQL 注入' }))
    const dialog = await screen.findByRole('dialog', { name: '删除漏洞' })
    expect(dialog).toHaveTextContent('订单查询 SQL 注入')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(findingsApi.deleteFinding).toHaveBeenCalledWith('f-1'))
  })

  it('支持勾选当前页漏洞与清除选择', async () => {
    renderPage()
    await screen.findByText('订单查询 SQL 注入')
    fireEvent.click(screen.getByRole('checkbox', { name: '选择全部漏洞' }))
    expect(screen.getByText('清除')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: '选择漏洞 订单查询 SQL 注入' })).toBeChecked()
    fireEvent.click(screen.getByText('清除'))
    expect(
      screen.getByRole('checkbox', { name: '选择漏洞 订单查询 SQL 注入' }),
    ).not.toBeChecked()
  })

  it('审计员只读态与分页', async () => {
    const many = Array.from({ length: 22 }, (_, index) =>
      makeFinding({
        id: `f-${index + 1}`,
        title: `漏洞 ${String(index + 1).padStart(2, '0')}`,
        updated_at: `2025-01-${String((index % 28) + 1).padStart(2, '0')}T00:00:00Z`,
      }),
    )
    findingsApi.listFindings.mockResolvedValue(many)
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('漏洞 22')

    expect(screen.queryByRole('checkbox', { name: '选择全部漏洞' })).not.toBeInTheDocument()
    const firstRow = screen.getAllByTestId('finding-row')[0]
    expect(within(firstRow).queryByRole('checkbox')).not.toBeInTheDocument()
    expect(
      within(firstRow).queryByRole('combobox', { name: /更新状态/ }),
    ).not.toBeInTheDocument()
    expect(within(firstRow).queryByRole('button', { name: /复测/ })).not.toBeInTheDocument()
    expect(within(firstRow).queryByRole('button', { name: /删除/ })).not.toBeInTheDocument()
    expect(within(firstRow).getByRole('button', { name: '深入 漏洞 22' })).toBeInTheDocument()
    expect(screen.queryByText('漏洞 02')).not.toBeInTheDocument()
    expect(screen.getByText('20 条/页 · 第 1-20 条 / 共 22 条')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '上一页' })).toBeDisabled()

    setAuthRole('WORKSPACE_OWNER')

    fireEvent.click(screen.getByRole('button', { name: '下一页' }))
    expect(await screen.findByText('漏洞 01')).toBeInTheDocument()
    expect(screen.getByText('20 条/页 · 第 21-22 条 / 共 22 条')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下一页' })).toBeDisabled()
  })
})
