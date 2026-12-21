import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const engagementsApi = vi.hoisted(() => ({
  createEngagement: vi.fn(),
  updateEngagement: vi.fn(),
}))
const extensionsApi = vi.hoisted(() => ({
  listSkills: vi.fn(),
  listMcpServers: vi.fn(),
  listCustomTools: vi.fn(),
}))
const runnersApi = vi.hoisted(() => ({ listRunners: vi.fn() }))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/engagements', () => engagementsApi)
vi.mock('@/api/extensions', () => extensionsApi)
vi.mock('@/api/runners', () => runnersApi)
vi.mock('@/stores/toastStore', () => toastMock)

import type { EngagementOut } from '@/api/types'
import { CreateEngagementDialog } from '@/features/engagements/CreateEngagementDialog'
import { EditEngagementDrawer } from '@/features/engagements/EditEngagementDrawer'
import { makeEngagement } from '@/test/fixtures'

function renderCreate(onClose = vi.fn()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <CreateEngagementDialog open workspaceId="ws-1" onClose={onClose} />
    </QueryClientProvider>,
  )
}

function renderEdit(engagement: EngagementOut, onClose = vi.fn()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <EditEngagementDrawer
        open
        workspaceId="ws-1"
        engagement={engagement}
        onClose={onClose}
      />
    </QueryClientProvider>,
  )
}

function hostTexts(dialog: HTMLElement): string[] {
  return within(dialog)
    .getAllByTestId('scope-preview-host')
    .map((element) => element.textContent ?? '')
}

beforeEach(() => {
  vi.clearAllMocks()
  engagementsApi.createEngagement.mockImplementation(async (_workspaceId: string, body: Record<string, unknown>) =>
    makeEngagement({ id: 'eng-new', name: String(body.name ?? '新任务') }),
  )
  engagementsApi.updateEngagement.mockImplementation(
    async (id: string, body: Record<string, unknown>) => ({
      ...makeEngagement({ id, name: String(body.name ?? '旧任务') }),
      ...body,
    }),
  )
  extensionsApi.listSkills.mockResolvedValue([])
  extensionsApi.listMcpServers.mockResolvedValue([])
  extensionsApi.listCustomTools.mockResolvedValue([])
  runnersApi.listRunners.mockResolvedValue([])
})

describe('新建/编辑渗透任务：白名单实时预览与提示', () => {
  it('新建：实时识别 URL/IP/域名并忽略邮箱，空结果展示未识别提示，文案与占位符更新', async () => {
    renderCreate()
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    expect(dialog).toHaveTextContent('测试目标与白名单范围、任务指令与规则')

    const target = within(dialog).getByLabelText('测试目标与白名单范围（必填）')
    const note = within(dialog).getByLabelText('任务指令与规则（推荐填写）')
    expect(target).toHaveAttribute(
      'placeholder',
      '输入目标 URL、域名或 IP（可填多个，系统将自动提取为安全网关放行白名单）',
    )
    expect(note).toHaveAttribute(
      'placeholder',
      '直接下发给 Agent 的高优先级指令：如重点排查方向、测试账号/Cookie、禁止操作事项等',
    )
    expect(
      within(dialog).getByText(
        '系统会自动提取 URL、域名或 IP 生成安全网关放行白名单，并作为 AI 的任务目标',
      ),
    ).toBeInTheDocument()
    expect(within(dialog).queryByTestId('scope-preview')).not.toBeInTheDocument()

    fireEvent.change(target, {
      target: {
        value:
          '请测试 https://cggl.example.edu.cn/login 与 http://10.1.2.3:8080/a，联系 user@example.com',
      },
    })
    expect(within(dialog).getByTestId('scope-preview')).toHaveTextContent('已识别放行范围：')
    expect(hostTexts(dialog)).toEqual(['cggl.example.edu.cn', '10.1.2.3'])
    const hosts = within(dialog).getAllByTestId('scope-preview-host')
    expect(hosts[0]).toHaveAttribute('title', expect.stringContaining('含子域名通配'))
    expect(hosts[1]).toHaveAttribute('title', expect.stringContaining('精确 IP'))

    fireEvent.change(target, { target: { value: '仅测试业务系统' } })
    expect(within(dialog).getByTestId('scope-preview-empty')).toHaveTextContent(
      '未识别到有效放行范围：请输入 URL、域名或 IP',
    )
    expect(within(dialog).queryByTestId('scope-preview')).not.toBeInTheDocument()
  })

  it('新建：目标为空时提示「请填写测试目标与白名单范围」且不提交', async () => {
    renderCreate()
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.change(within(dialog).getByLabelText('任务名称'), {
      target: { value: '空白目标' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    expect(await within(dialog).findByText('请填写测试目标与白名单范围')).toBeInTheDocument()
    expect(engagementsApi.createEngagement).not.toHaveBeenCalled()
  })

  it('新建：指令含域名但目标无主机时拦截提交，点击填入白名单范围后可提交并保留 payload 映射', async () => {
    const onClose = vi.fn()
    renderCreate(onClose)
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.change(within(dialog).getByLabelText('任务名称'), {
      target: { value: '白名单校验任务' },
    })
    const target = within(dialog).getByLabelText('测试目标与白名单范围（必填）')
    const note = within(dialog).getByLabelText('任务指令与规则（推荐填写）')
    fireEvent.change(target, { target: { value: '仅测试业务系统' } })
    const noteText = '重点检查 https://cggl.ywicc.edu.cn/admin 的后台鉴权'
    fireEvent.change(note, { target: { value: noteText } })

    expect(within(dialog).getByTestId('scope-note-hosts-hint')).toHaveTextContent(
      'cggl.ywicc.edu.cn',
    )
    expect(within(dialog).getByTestId('scope-autofill-button')).toHaveTextContent(
      '填入白名单范围',
    )

    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      '「任务指令与规则」中识别到 cggl.ywicc.edu.cn，但「测试目标与白名单范围」中未提取到有效 URL、域名或 IP；请补充到白名单范围或点击“填入白名单范围”',
    )
    expect(engagementsApi.createEngagement).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByTestId('scope-autofill-button'))
    expect(target).toHaveValue('仅测试业务系统\ncggl.ywicc.edu.cn')
    expect(hostTexts(dialog)).toEqual(['cggl.ywicc.edu.cn'])
    expect(within(dialog).queryByTestId('scope-note-hosts-hint')).not.toBeInTheDocument()
    expect(within(dialog).queryByTestId('scope-preview-empty')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    await waitFor(() =>
      expect(engagementsApi.createEngagement).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          name: '白名单校验任务',
          description: '仅测试业务系统\ncggl.ywicc.edu.cn',
          safety_policy: expect.objectContaining({ note: noteText }),
        }),
      ),
    )
    expect(onClose).toHaveBeenCalled()
  })

  it('新建：有效目标 URL 走原提交映射（description=target.trim / note 保留）', async () => {
    renderCreate()
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.change(within(dialog).getByLabelText('任务名称'), {
      target: { value: ' 订单越权评估 ' },
    })
    fireEvent.change(within(dialog).getByLabelText('测试目标与白名单范围（必填）'), {
      target: { value: '  https://shop.example.com  ' },
    })
    fireEvent.change(within(dialog).getByLabelText('任务指令与规则（推荐填写）'), {
      target: { value: ' 仅使用测试账号  ' },
    })
    expect(hostTexts(dialog)).toEqual(['shop.example.com'])

    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    await waitFor(() =>
      expect(engagementsApi.createEngagement).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          name: '订单越权评估',
          description: 'https://shop.example.com',
          operation_mode: 'READ_ONLY',
          safety_policy: expect.objectContaining({ note: '仅使用测试账号' }),
        }),
      ),
    )
  })

  it('编辑：回填有效目标时展示放行范围预览并使用新文案，保存映射不变', async () => {
    const engagement = makeEngagement({
      id: 'eng-1',
      workspace_id: 'ws-1',
      name: '旧任务',
      status: 'DRAFT',
      description: 'https://shop.example.com',
      safety_policy: { note: '仅只读探测' },
    })
    renderEdit(engagement)
    const dialog = await screen.findByRole('dialog', { name: '编辑渗透任务' })
    const target = within(dialog).getByLabelText('测试目标与白名单范围（必填）')
    await waitFor(() => expect(target).toHaveValue('https://shop.example.com'))
    expect(dialog).toHaveTextContent('测试目标与白名单范围、任务指令与规则')
    expect(within(dialog).getByTestId('scope-preview')).toHaveTextContent(
      '已识别放行范围：',
    )
    expect(hostTexts(dialog)).toEqual(['shop.example.com'])
    expect(within(dialog).getByLabelText('任务指令与规则（推荐填写）')).toHaveValue(
      '仅只读探测',
    )

    fireEvent.click(within(dialog).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(engagementsApi.updateEngagement).toHaveBeenCalledWith(
        'eng-1',
        expect.objectContaining({
          name: '旧任务',
          description: 'https://shop.example.com',
          operation_mode: 'READ_ONLY',
          safety_policy: expect.objectContaining({ note: '仅只读探测' }),
        }),
      ),
    )
  })

  it('编辑：目标无主机且指令含域名时拦截保存，一键填入后通过校验并保留 note', async () => {
    const engagement = makeEngagement({
      id: 'eng-1',
      workspace_id: 'ws-1',
      name: '旧任务',
      status: 'DRAFT',
      description: '仅测试业务系统',
      safety_policy: { note: '检查 https://cggl.ywicc.edu.cn/admin' },
    })
    renderEdit(engagement)
    const dialog = await screen.findByRole('dialog', { name: '编辑渗透任务' })
    const target = within(dialog).getByLabelText('测试目标与白名单范围（必填）')
    await waitFor(() => expect(target).toHaveValue('仅测试业务系统'))
    expect(within(dialog).getByTestId('scope-preview-empty')).toBeInTheDocument()
    expect(within(dialog).getByTestId('scope-note-hosts-hint')).toHaveTextContent(
      'cggl.ywicc.edu.cn',
    )

    fireEvent.click(within(dialog).getByRole('button', { name: '保存更改' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      '「任务指令与规则」中识别到 cggl.ywicc.edu.cn，但「测试目标与白名单范围」中未提取到有效 URL、域名或 IP',
    )
    expect(engagementsApi.updateEngagement).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByTestId('scope-autofill-button'))
    expect(target).toHaveValue('仅测试业务系统\ncggl.ywicc.edu.cn')
    expect(hostTexts(dialog)).toEqual(['cggl.ywicc.edu.cn'])
    expect(within(dialog).queryByTestId('scope-note-hosts-hint')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(engagementsApi.updateEngagement).toHaveBeenCalledWith(
        'eng-1',
        expect.objectContaining({
          description: '仅测试业务系统\ncggl.ywicc.edu.cn',
          safety_policy: expect.objectContaining({
            note: '检查 https://cggl.ywicc.edu.cn/admin',
          }),
        }),
      ),
    )
  })
})
