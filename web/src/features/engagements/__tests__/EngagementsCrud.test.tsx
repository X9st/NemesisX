import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { selectOption } from '@/test/select'

const api = vi.hoisted(() => ({
  listEngagements: vi.fn(),
  createEngagement: vi.fn(),
  deleteEngagement: vi.fn(),
  updateEngagement: vi.fn(),
  downloadEngagementArchive: vi.fn(),
  restoreEngagementArchive: vi.fn(),
  controlEngagement: vi.fn(),
}))

const runnersApi = vi.hoisted(() => ({ listRunners: vi.fn() }))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/engagements', () => api)
vi.mock('@/api/runners', () => runnersApi)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@tanstack/react-router', async () => {
  const { createElement } = await import('react')
  return {
    Link: ({
      children,
      className,
      'aria-label': ariaLabel,
      title,
    }: {
      children?: import('react').ReactNode
      className?: string
      'aria-label'?: string
      title?: string
    }) => createElement('a', { href: '#', className, 'aria-label': ariaLabel, title }, children),
    useNavigate: () => vi.fn(),
    useSearch: () => ({}),
  }
})

import { EngagementsPage } from '@/features/engagements/EngagementsPage'
import { makeEngagement, setAuthRole } from '@/test/fixtures'

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <EngagementsPage />
    </QueryClientProvider>,
  )
}

const draft = makeEngagement({
  id: 'eng-1',
  name: '旧任务',
  status: 'DRAFT',
  description: 'https://shop.example.com',
})
const running = makeEngagement({ id: 'eng-2', name: '运行中任务', status: 'RUNNING' })

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.listEngagements.mockResolvedValue([draft, running])
  api.updateEngagement.mockImplementation(async (_id: string, body: Record<string, unknown>) => ({
    ...draft,
    ...body,
  }))
  api.deleteEngagement.mockResolvedValue(undefined)
  api.controlEngagement.mockImplementation(async (id: string) => ({ ...draft, id }))
  runnersApi.listRunners.mockResolvedValue([])
})

describe('EngagementsPage CRUD', () => {
  it('通过抽屉编辑任务并提交 PATCH', async () => {
    renderPage()
    await screen.findByText('旧任务')
    fireEvent.click(screen.getByRole('button', { name: '编辑配置 旧任务' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑渗透任务' })
    const nameInput = within(drawer).getByLabelText('任务名称')
    expect(nameInput).toHaveValue('旧任务')
    fireEvent.change(nameInput, { target: { value: '新任务' } })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(api.updateEngagement).toHaveBeenCalledWith(
        'eng-1',
        expect.objectContaining({ name: '新任务', operation_mode: 'READ_ONLY' }),
      ),
    )
  })

  it('删除任务弹出专属确认弹窗并提交清理选项', async () => {
    renderPage()
    await screen.findByText('旧任务')
    fireEvent.click(screen.getByRole('button', { name: '删除 旧任务' }))
    const dialog = await screen.findByRole('dialog', { name: '确认删除任务「旧任务」？' })
    expect(dialog).toHaveTextContent('同时清理关联数据')
    expect(within(dialog).getByRole('checkbox', { name: '全部删除' })).not.toBeChecked()
    fireEvent.click(within(dialog).getByRole('checkbox', { name: '关联漏洞' }))
    fireEvent.click(within(dialog).getByRole('button', { name: '删除' }))
    await waitFor(() =>
      expect(api.deleteEngagement).toHaveBeenCalledWith('eng-1', {
        delete_assets: false,
        delete_findings: true,
        delete_playbooks: false,
        delete_evidence: false,
        delete_llm_logs: false,
      }),
    )
  })

  it('RUNNING 状态任务在前端直接拦截并提示先停止', async () => {
    renderPage()
    await screen.findByText('运行中任务')
    fireEvent.click(screen.getByRole('button', { name: '删除 运行中任务' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(api.deleteEngagement).not.toHaveBeenCalled()
    expect(toastMock.toast.error).toHaveBeenCalledWith(
      '任务正在运行或处于活动状态，请先停止或取消任务后再删除',
    )
  })

  it('SECURITY_AUDITOR 看不到变更类图标按钮，只保留只读操作', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('旧任务')
    expect(screen.queryByRole('button', { name: '编辑配置 旧任务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除 旧任务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '启动任务 旧任务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '归档 旧任务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '重命名 旧任务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '暂停任务 运行中任务' })).not.toBeInTheDocument()
    const viewLink = screen.getByRole('link', { name: '进入工作台 旧任务' })
    expect(viewLink).toHaveClass('p-1.5', 'rounded-md', 'hover:bg-slate-100')
    expect(viewLink).not.toHaveClass('border')
    expect(screen.getByRole('button', { name: '导出任务包 旧任务' })).toHaveClass(
      'p-1.5',
      'rounded-md',
      'hover:bg-slate-100',
    )
  })
})

describe('EngagementsPage 列表工具栏与表格', () => {
  it('搜索、状态与模式筛选生效并显示条数统计', async () => {
    const alpha = makeEngagement({
      id: 'aaaa1111-1111-1111-1111-111111111111',
      name: '订单系统测试',
      description: 'https://shop.example 授权范围',
      operation_mode: 'READ_ONLY',
      finding_counts: { critical: 0, high: 2, medium: 1, low: 0 },
    })
    const beta = makeEngagement({
      id: 'bbbb2222-2222-2222-2222-222222222222',
      name: '支付接口检查',
      description: 'https://pay.example',
      operation_mode: 'ACTIVE_VERIFY',
      status: 'COMPLETED',
      finding_counts: { critical: 1, high: 0, medium: 0, low: 3 },
    })
    api.listEngagements.mockResolvedValue([alpha, beta])
    renderPage()
    await screen.findByText('订单系统测试')
    expect(screen.getByText('共 2 条')).toBeInTheDocument()

    const alphaRow = screen.getAllByTestId('engagement-row')[0]
    expect(alphaRow).toHaveTextContent('0/2/1/0')
    expect(within(alphaRow).getByTitle('严重 0 · 高危 2 · 中危 1 · 低危 0')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('搜索渗透任务'), { target: { value: '支付' } })
    expect(screen.getByText('支付接口检查')).toBeInTheDocument()
    expect(screen.queryByText('订单系统测试')).not.toBeInTheDocument()
    expect(screen.getByText('共 1 条')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('搜索渗透任务'), { target: { value: 'aaaa1111' } })
    expect(screen.getByText('订单系统测试')).toBeInTheDocument()
    expect(screen.queryByText('支付接口检查')).not.toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('搜索渗透任务'), { target: { value: '' } })
    selectOption(screen.getByRole('combobox', { name: '按状态筛选' }), '已完成')
    expect(screen.getByText('支付接口检查')).toBeInTheDocument()
    expect(screen.queryByText('订单系统测试')).not.toBeInTheDocument()

    selectOption(screen.getByRole('combobox', { name: '按状态筛选' }), '全部状态')
    selectOption(screen.getByRole('combobox', { name: '按验证模式筛选' }), '仅信息收集')
    expect(screen.getByText('订单系统测试')).toBeInTheDocument()
    expect(screen.queryByText('支付接口检查')).not.toBeInTheDocument()
  })

  it('渲染紧凑时间、运行时长、Token 缩写与 5 个等宽图标操作', async () => {
    api.listEngagements.mockResolvedValue([
      makeEngagement({
        id: 'eng-token',
        name: '归档任务',
        status: 'COMPLETED',
        created_at: '2025-12-19T05:38:00Z',
        updated_at: '2025-12-19T08:42:00Z',
        token_usage: {
          prompt_tokens: 12400,
          cached_tokens: 1200,
          completion_tokens: 3200,
          total_tokens: 15600,
        },
        finding_counts: { critical: 0, high: 1, medium: 1, low: 0 },
      }),
    ])
    renderPage()
    await screen.findByText('归档任务')
    const tokenUsage = screen.getByLabelText('入 12.4K · 缓 1.2K · 出 3.2K')
    expect(tokenUsage).toHaveClass('whitespace-nowrap', 'tabular-nums')
    expect(within(tokenUsage).getByText('缓')).toHaveClass('text-slate-500')
    expect(within(tokenUsage).getByText('1.2K')).toHaveClass('text-slate-900', 'font-medium')
    expect(tokenUsage).toHaveAttribute('title', '总 Token：15,600')
    expect(screen.getByRole('columnheader', { name: 'Token' })).toHaveClass('whitespace-nowrap')
    expect(screen.getByText('3h 4m')).toBeInTheDocument()
    expect(screen.getByText(/\d{2}-\d{2} \d{2}:\d{2}/)).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: '状态' })).toHaveClass('whitespace-nowrap')
    expect(screen.getByRole('columnheader', { name: '验证模式' })).toHaveClass('whitespace-nowrap')
    expect(screen.getByRole('columnheader', { name: '操作' })).toHaveClass('whitespace-nowrap')

    const row = screen.getAllByTestId('engagement-row')[0]
    expect(row).toHaveTextContent('0/1/1/0')
    const viewLink = within(row).getByRole('link', { name: '进入工作台 归档任务' })
    expect(viewLink).toHaveClass('p-1.5', 'rounded-md', 'hover:bg-slate-100')
    expect(viewLink).not.toHaveClass('border')
    expect(within(row).getByRole('button', { name: '启动任务 归档任务' })).toBeDisabled()
    const archiveEdit = within(row).getByRole('button', { name: '编辑配置 归档任务' })
    expect(archiveEdit).toHaveClass('p-1.5', 'rounded-md', 'hover:bg-slate-100')
    expect(archiveEdit).toBeDisabled()
    expect(within(row).getByRole('button', { name: '导出任务包 归档任务' })).toHaveClass(
      'p-1.5',
      'hover:bg-slate-100',
    )
    const deleteButton = within(row).getByRole('button', { name: '删除 归档任务' })
    expect(deleteButton).toHaveClass('p-1.5', 'rounded-md', 'hover:bg-red-50', 'text-red-400')
    expect(deleteButton).not.toHaveClass('border')
  })

  it('启动/暂停图标按状态动态切换并调用控制接口', async () => {
    renderPage()
    await screen.findByText('旧任务')
    expect(screen.getByRole('button', { name: '暂停任务 运行中任务' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '启动任务 旧任务' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'start'))
    fireEvent.click(screen.getByRole('button', { name: '暂停任务 运行中任务' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-2', 'pause'))
  })

  it('支持状态与创建时间排序', async () => {
    const draftItem = makeEngagement({
      id: 'eng-a',
      name: '草稿任务',
      status: 'DRAFT',
      created_at: '2025-01-01T00:00:00Z',
    })
    const runningItem = makeEngagement({
      id: 'eng-b',
      name: '运行任务',
      status: 'RUNNING',
      created_at: '2025-01-03T00:00:00Z',
    })
    const completedItem = makeEngagement({
      id: 'eng-c',
      name: '完成任务',
      status: 'COMPLETED',
      created_at: '2025-01-02T00:00:00Z',
    })
    api.listEngagements.mockResolvedValue([completedItem, draftItem, runningItem])
    renderPage()
    await screen.findByText('草稿任务')

    fireEvent.click(screen.getByRole('button', { name: '按状态排序' }))
    await waitFor(() =>
      expect(screen.getAllByTestId('engagement-row')[0]).toHaveTextContent('草稿任务'),
    )
    fireEvent.click(screen.getByRole('button', { name: '按状态排序' }))
    await waitFor(() =>
      expect(screen.getAllByTestId('engagement-row')[0]).toHaveTextContent('完成任务'),
    )

    fireEvent.click(screen.getByRole('button', { name: '按创建时间排序' }))
    await waitFor(() =>
      expect(screen.getAllByTestId('engagement-row')[0]).toHaveTextContent('运行任务'),
    )
    fireEvent.click(screen.getByRole('button', { name: '按创建时间排序' }))
    await waitFor(() =>
      expect(screen.getAllByTestId('engagement-row')[0]).toHaveTextContent('草稿任务'),
    )
  })

  it('当前任务/已归档分段切换过滤列表，并移除大段副标题', async () => {
    const archived = makeEngagement({
      id: 'eng-archived',
      name: '已归档任务',
      status: 'ARCHIVED',
    })
    api.listEngagements.mockResolvedValue([draft, archived])
    renderPage()
    await screen.findByText('旧任务')
    expect(screen.queryByText('已归档任务')).not.toBeInTheDocument()
    expect(
      screen.queryByText(/每个渗透任务对应一次可回溯/),
    ).not.toBeInTheDocument()
    const scopeGroup = screen.getByRole('group', { name: '任务视图切换' })
    const activeTab = within(scopeGroup).getByRole('button', { name: '当前任务' })
    const archivedTab = within(scopeGroup).getByRole('button', { name: '已归档' })
    expect(activeTab).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(archivedTab)
    expect(await screen.findByText('已归档任务')).toBeInTheDocument()
    expect(screen.queryByText('旧任务')).not.toBeInTheDocument()
    expect(archivedTab).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('共 1 条')).toBeInTheDocument()

    fireEvent.click(activeTab)
    expect(await screen.findByText('旧任务')).toBeInTheDocument()
    expect(screen.queryByText('已归档任务')).not.toBeInTheDocument()
  })

  it('支持勾选多个任务批量删除，运行中任务不可勾选', async () => {
    const completed = makeEngagement({
      id: 'eng-done',
      name: '已完成任务',
      status: 'COMPLETED',
    })
    api.listEngagements.mockResolvedValue([draft, completed, running])
    renderPage()
    await screen.findByText('旧任务')
    const draftCheckbox = screen.getByRole('checkbox', { name: '选择任务 旧任务' })
    const doneCheckbox = screen.getByRole('checkbox', { name: '选择任务 已完成任务' })
    const runningCheckbox = screen.getByRole('checkbox', { name: '选择任务 运行中任务' })
    expect(runningCheckbox).toBeDisabled()

    fireEvent.click(draftCheckbox)
    fireEvent.click(doneCheckbox)
    const bulkButton = await screen.findByRole('button', { name: '批量删除（2）' })
    fireEvent.click(bulkButton)
    const dialog = await screen.findByRole('dialog', { name: '确认删除 2 个任务？' })
    expect(dialog).toHaveTextContent('旧任务')
    expect(dialog).toHaveTextContent('已完成任务')
    fireEvent.click(within(dialog).getByRole('button', { name: '删除' }))
    await waitFor(() =>
      expect(api.deleteEngagement).toHaveBeenCalledWith('eng-1', expect.any(Object)),
    )
    expect(api.deleteEngagement).toHaveBeenCalledWith('eng-done', expect.any(Object))
    expect(toastMock.toast.success).toHaveBeenCalledWith('已删除 2 个渗透任务')
  })

  it('任务行支持归档与取消归档，活动状态任务禁止归档', async () => {
    const archived = makeEngagement({
      id: 'eng-archived',
      name: '已归档任务',
      status: 'ARCHIVED',
    })
    api.listEngagements.mockResolvedValue([draft, running, archived])
    renderPage()
    await screen.findByText('旧任务')

    const draftRow = screen.getAllByTestId('engagement-row')[0]
    fireEvent.click(within(draftRow).getByRole('button', { name: '归档 旧任务' }))
    await waitFor(() => expect(api.controlEngagement).toHaveBeenCalledWith('eng-1', 'archive'))
    expect(toastMock.toast.success).toHaveBeenCalledWith('已归档任务「旧任务」')

    const runningRow = screen.getAllByTestId('engagement-row')[1]
    const runningArchive = within(runningRow).getByRole('button', { name: '归档 运行中任务' })
    expect(runningArchive).toBeDisabled()

    fireEvent.click(within(screen.getByRole('group', { name: '任务视图切换' })).getByRole('button', { name: '已归档' }))
    const archivedRow = await screen.findByTestId('engagement-row')
    expect(within(archivedRow).queryByRole('button', { name: '归档 已归档任务' })).not.toBeInTheDocument()
    fireEvent.click(within(archivedRow).getByRole('button', { name: '取消归档 已归档任务' }))
    await waitFor(() =>
      expect(api.controlEngagement).toHaveBeenCalledWith('eng-archived', 'unarchive'),
    )
    expect(toastMock.toast.success).toHaveBeenCalledWith('已取消归档任务「已归档任务」')
  })

  it('筛选栏与表格合并在同一张圆角卡片内，主按钮使用深色样式', async () => {
    api.listEngagements.mockResolvedValue([
      makeEngagement({
        id: 'eng-mode',
        name: '验证模式任务',
        status: 'DRAFT',
        operation_mode: 'ACTIVE_VERIFY',
      }),
    ])
    renderPage()
    await screen.findByText('验证模式任务')
    const searchInput = screen.getByLabelText('搜索渗透任务')
    const card = searchInput.closest('div.rounded-xl')
    expect(card).not.toBeNull()
    expect(card).toContainElement(screen.getByRole('table'))
    expect(screen.getByRole('button', { name: '新建渗透任务' })).toHaveClass(
      'bg-slate-900',
      'text-white',
    )
    const row = screen.getAllByTestId('engagement-row')[0]
    const modeBadge = within(row).getByText('允许漏洞验证')
    expect(modeBadge).toHaveClass('bg-amber-50', 'text-amber-700')
  })

  it('底部标准分页栏展示范围并支持上一页/下一页', async () => {
    const items = Array.from({ length: 23 }, (_, index) =>
      makeEngagement({
        id: `eng-${String(index + 1).padStart(2, '0')}`,
        name: `任务 ${String(index + 1).padStart(2, '0')}`,
      }),
    )
    api.listEngagements.mockResolvedValue(items)
    renderPage()
    await screen.findByText('任务 01')
    expect(screen.getByRole('combobox', { name: '每页条数' })).toHaveTextContent('20 条/页')
    expect(screen.getByText('第 1-20 条 / 共 23 条')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '上一页' })).toBeDisabled()
    expect(screen.queryByText('任务 21')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '下一页' }))
    expect(await screen.findByText('第 21-23 条 / 共 23 条')).toBeInTheDocument()
    expect(screen.getByText('任务 21')).toBeInTheDocument()
    expect(screen.queryByText('任务 01')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下一页' })).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: '上一页' }))
    expect(await screen.findByText('任务 01')).toBeInTheDocument()

    selectOption(screen.getByRole('combobox', { name: '每页条数' }), '10 条/页')
    expect(await screen.findByText('第 1-10 条 / 共 23 条')).toBeInTheDocument()
    expect(screen.getByText('任务 01')).toBeInTheDocument()
    expect(screen.queryByText('任务 11')).not.toBeInTheDocument()
  })
})

describe('EngagementsPage 编辑锁与原地改名', () => {
  it('非 DRAFT 编辑配置按钮禁用并提示锁定，DRAFT 可打开编辑抽屉', async () => {
    renderPage()
    await screen.findByText('旧任务')
    const rows = screen.getAllByTestId('engagement-row')
    const draftRow = rows[0]
    const runningRow = rows[1]

    expect(
      within(draftRow).getByRole('button', { name: '编辑配置 旧任务' }),
    ).toBeEnabled()

    const lockedButton = within(runningRow).getByRole('button', {
      name: '编辑配置 运行中任务',
    })
    expect(lockedButton).toBeDisabled()
    const lockedTooltip =
      '任务已启动，执行配置不可修改（可在名称旁快捷改名，或在工作台内新建分支调整方向）'
    expect(lockedButton).toHaveAttribute('title', lockedTooltip)
    expect(within(runningRow).getAllByTitle(lockedTooltip).length).toBeGreaterThan(0)
    fireEvent.click(lockedButton)
    expect(
      screen.queryByRole('dialog', { name: '编辑渗透任务' }),
    ).not.toBeInTheDocument()

    fireEvent.click(within(draftRow).getByRole('button', { name: '编辑配置 旧任务' }))
    expect(
      await screen.findByRole('dialog', { name: '编辑渗透任务' }),
    ).toBeInTheDocument()
  })

  it('任意状态任务都可在名称处原地快捷改名并按 Enter 保存', async () => {
    let items = [draft, running]
    api.listEngagements.mockImplementation(async () => items)
    api.updateEngagement.mockImplementation(
      async (id: string, body: { name?: string }) => {
        items = items.map((item) =>
          item.id === id ? { ...item, name: body.name ?? item.name } : item,
        )
        return items.find((item) => item.id === id)!
      },
    )
    renderPage()
    await screen.findByText('运行中任务')

    fireEvent.click(screen.getByRole('button', { name: '重命名 运行中任务' }))
    const input = screen.getByRole('textbox', { name: '重命名 运行中任务' })
    expect(input).toHaveValue('运行中任务')
    fireEvent.change(input, { target: { value: '  新名称  ' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() =>
      expect(api.updateEngagement).toHaveBeenCalledWith('eng-2', { name: '新名称' }),
    )
    await waitFor(() =>
      expect(
        screen.queryByRole('textbox', { name: '重命名 运行中任务' }),
      ).not.toBeInTheDocument(),
    )
    expect(await screen.findByText('新名称')).toBeInTheDocument()
    expect(toastMock.toast.success).toHaveBeenCalledWith('已重命名为「新名称」')
  })

  it('原地改名按 Esc、失焦、空值或未变更时取消且不提交', async () => {
    renderPage()
    await screen.findByText('旧任务')

    fireEvent.click(screen.getByRole('button', { name: '重命名 旧任务' }))
    const input = screen.getByRole('textbox', { name: '重命名 旧任务' })
    fireEvent.change(input, { target: { value: '临时名称' } })
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(
      screen.queryByRole('textbox', { name: '重命名 旧任务' }),
    ).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '重命名 旧任务' }))
    const blurInput = screen.getByRole('textbox', { name: '重命名 旧任务' })
    fireEvent.change(blurInput, { target: { value: '失焦名称' } })
    fireEvent.blur(blurInput)
    expect(
      screen.queryByRole('textbox', { name: '重命名 旧任务' }),
    ).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '重命名 旧任务' }))
    const unchanged = screen.getByRole('textbox', { name: '重命名 旧任务' })
    fireEvent.keyDown(unchanged, { key: 'Enter' })
    expect(
      screen.queryByRole('textbox', { name: '重命名 旧任务' }),
    ).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '重命名 旧任务' }))
    const blank = screen.getByRole('textbox', { name: '重命名 旧任务' })
    fireEvent.change(blank, { target: { value: '   ' } })
    fireEvent.keyDown(blank, { key: 'Enter' })
    expect(
      screen.queryByRole('textbox', { name: '重命名 旧任务' }),
    ).not.toBeInTheDocument()

    expect(api.updateEngagement).not.toHaveBeenCalled()
  })

  it('原地改名失败时提示错误并保留输入框', async () => {
    api.updateEngagement.mockRejectedValueOnce(new Error('名称更新失败'))
    renderPage()
    await screen.findByText('旧任务')

    fireEvent.click(screen.getByRole('button', { name: '重命名 旧任务' }))
    const input = screen.getByRole('textbox', { name: '重命名 旧任务' })
    fireEvent.change(input, { target: { value: '新名称' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() =>
      expect(toastMock.toast.error).toHaveBeenCalledWith('名称更新失败'),
    )
    expect(screen.getByRole('textbox', { name: '重命名 旧任务' })).toHaveValue('新名称')
  })
})
