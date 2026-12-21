import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  listRetests: vi.fn(),
  createRetest: vi.fn(),
  updateFindingStatus: vi.fn(),
  updateFinding: vi.fn(),
  deleteFinding: vi.fn(),
}))

vi.mock('@/api/findings', () => api)

import type { FindingOut, RetestOut } from '@/api/types'
import { FindingDetail } from '@/features/findings/FindingDetail'
import { selectWithin } from '@/test/select'
import { makeFinding, setAuthRole } from '@/test/fixtures'

function renderDetail(finding: FindingOut) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <FindingDetail finding={finding} />
    </QueryClientProvider>,
  )
}

const fixedRetest: RetestOut = {
  id: 'retest-1',
  finding_id: 'finding-1',
  playbook_id: 'playbook-1',
  execution_mode: 'DETERMINISTIC_PLAYBOOK',
  result: 'FIXED',
  token_cost: 0,
  evidence_capsule_id: null,
  triggered_by_user_id: 'user-1',
  created_at: '2025-01-02T00:00:00Z',
  reason: '断言通过：响应中不再包含 SQL 报错',
  replay: null,
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.listRetests.mockResolvedValue([])
})

describe('FindingDetail', () => {
  it('按当前状态渲染允许的流转按钮', () => {
    renderDetail(makeFinding({ status: 'TRIAGING' }))
    expect(screen.getByRole('button', { name: '标记为已确认' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '标记为误报' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '标记为已忽略' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '标记为已修复' })).not.toBeInTheDocument()
  })

  it('FIXED 状态只允许重新打开', () => {
    renderDetail(makeFinding({ status: 'FIXED' }))
    expect(screen.getByRole('button', { name: '标记为已复现' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '标记为已确认' })).not.toBeInTheDocument()
  })

  it('点击流转按钮调用 PATCH 接口', async () => {
    api.updateFindingStatus.mockResolvedValue(makeFinding({ status: 'CONFIRMED' }))
    const onUpdated = vi.fn()
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    render(
      <QueryClientProvider client={queryClient}>
        <FindingDetail finding={makeFinding({ status: 'TRIAGING' })} onUpdated={onUpdated} />
      </QueryClientProvider>,
    )

    fireEvent.click(screen.getByRole('button', { name: '标记为已确认' }))
    await waitFor(() =>
      expect(api.updateFindingStatus).toHaveBeenCalledWith('finding-1', 'CONFIRMED'),
    )
    await waitFor(() => expect(onUpdated).toHaveBeenCalled())
  })

  it('PoC 脚本复测调用接口并展示结果卡片', async () => {
    api.createRetest.mockResolvedValue(fixedRetest)
    renderDetail(makeFinding({ status: 'CONFIRMED' }))

    fireEvent.click(screen.getByRole('button', { name: 'PoC 脚本复测' }))

    await waitFor(() =>
      expect(api.createRetest).toHaveBeenCalledWith('finding-1', { mode: 'deterministic' }),
    )

    const card = await screen.findByTestId('retest-result')
    expect(card).toHaveTextContent('已修复')
    expect(card).toHaveTextContent('PoC 验证脚本')
    expect(card).toHaveTextContent('断言通过')
    expect(card).toHaveTextContent('Token 消耗 0')
  })

  it('AI 自适应复测使用 ai 模式', async () => {
    api.createRetest.mockResolvedValue({
      ...fixedRetest,
      execution_mode: 'AI_ADAPTIVE_FALLBACK',
      result: 'INCONCLUSIVE',
      token_cost: 1234,
    })
    renderDetail(makeFinding({ status: 'CONFIRMED' }))

    fireEvent.click(screen.getByRole('button', { name: 'AI 自适应复测' }))
    await waitFor(() =>
      expect(api.createRetest).toHaveBeenCalledWith('finding-1', { mode: 'ai' }),
    )
    const card = await screen.findByTestId('retest-result')
    expect(card).toHaveTextContent('需人工复核')
    expect(card).toHaveTextContent('AI 自适应复测')
  })

  it('SECURITY_AUDITOR 无法流转或复测', () => {
    setAuthRole('SECURITY_AUDITOR')
    renderDetail(makeFinding({ status: 'TRIAGING' }))
    expect(screen.getByRole('button', { name: '标记为已确认' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'PoC 脚本复测' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: '编辑' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除' })).not.toBeInTheDocument()
  })

  it('编辑漏洞通过抽屉回填并提交 PATCH', async () => {
    api.updateFinding.mockResolvedValue(
      makeFinding({ title: '更新后的漏洞标题', severity: 'CRITICAL', cvss_score: 9.8 }),
    )
    renderDetail(makeFinding())
    fireEvent.click(screen.getByRole('button', { name: '编辑' }))

    const drawer = await screen.findByRole('dialog', { name: '编辑漏洞信息' })
    expect(within(drawer).getByLabelText('漏洞标题')).toHaveValue('订单查询接口存在 SQL 注入')
    expect(within(drawer).getByRole('combobox', { name: '严重等级' })).toHaveTextContent(
      '高危',
    )

    fireEvent.change(within(drawer).getByLabelText('漏洞标题'), {
      target: { value: '更新后的漏洞标题' },
    })
    selectWithin(drawer, '严重等级', '严重')
    fireEvent.change(within(drawer).getByLabelText('CVSS 评分'), {
      target: { value: '9.8' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))

    await waitFor(() =>
      expect(api.updateFinding).toHaveBeenCalledWith(
        'finding-1',
        expect.objectContaining({
          title: '更新后的漏洞标题',
          severity: 'CRITICAL',
          cvss_score: 9.8,
        }),
      ),
    )
  })

  it('删除漏洞需要二次确认并在确认后调用接口', async () => {
    api.deleteFinding.mockResolvedValue(undefined)
    const onDeleted = vi.fn()
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    render(
      <QueryClientProvider client={queryClient}>
        <FindingDetail finding={makeFinding()} onDeleted={onDeleted} />
      </QueryClientProvider>,
    )

    fireEvent.click(screen.getByRole('button', { name: '删除' }))
    const dialog = await screen.findByRole('dialog', { name: '删除漏洞' })
    expect(dialog).toHaveTextContent('订单查询接口存在 SQL 注入')
    expect(api.deleteFinding).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(api.deleteFinding).toHaveBeenCalledWith('finding-1'))
    await waitFor(() => expect(onDeleted).toHaveBeenCalled())
  })
})
