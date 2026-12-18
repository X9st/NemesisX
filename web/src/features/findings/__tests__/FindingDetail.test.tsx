import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  listRetests: vi.fn(),
  createRetest: vi.fn(),
  updateFindingStatus: vi.fn(),
}))

vi.mock('@/api/findings', () => api)

import type { FindingOut, RetestOut } from '@/api/types'
import { FindingDetail } from '@/features/findings/FindingDetail'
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
    expect(screen.getByRole('button', { name: '标记为风险接受' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '标记为已修复' })).not.toBeInTheDocument()
  })

  it('FIXED 状态只允许重新打开', () => {
    renderDetail(makeFinding({ status: 'FIXED' }))
    expect(screen.getByRole('button', { name: '标记为重新打开' })).toBeInTheDocument()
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

  it('0-Token 剧本复测调用接口并展示结果卡片', async () => {
    api.createRetest.mockResolvedValue(fixedRetest)
    renderDetail(makeFinding({ status: 'CONFIRMED' }))

    fireEvent.click(screen.getByRole('button', { name: '0-Token 剧本复测' }))

    await waitFor(() =>
      expect(api.createRetest).toHaveBeenCalledWith('finding-1', { mode: 'deterministic' }),
    )

    const card = await screen.findByTestId('retest-result')
    expect(card).toHaveTextContent('FIXED')
    expect(card).toHaveTextContent('DETERMINISTIC_PLAYBOOK')
    expect(card).toHaveTextContent('断言通过')
    expect(card).toHaveTextContent('token 0')
  })

  it('AI 兜底复测使用 ai 模式', async () => {
    api.createRetest.mockResolvedValue({
      ...fixedRetest,
      execution_mode: 'AI_ADAPTIVE_FALLBACK',
      result: 'INCONCLUSIVE',
      token_cost: 1234,
    })
    renderDetail(makeFinding({ status: 'CONFIRMED' }))

    fireEvent.click(screen.getByRole('button', { name: 'AI 兜底复测' }))
    await waitFor(() =>
      expect(api.createRetest).toHaveBeenCalledWith('finding-1', { mode: 'ai' }),
    )
    const card = await screen.findByTestId('retest-result')
    expect(card).toHaveTextContent('INCONCLUSIVE')
    expect(card).toHaveTextContent('AI_ADAPTIVE_FALLBACK')
  })

  it('SECURITY_AUDITOR 无法流转或复测', () => {
    setAuthRole('SECURITY_AUDITOR')
    renderDetail(makeFinding({ status: 'TRIAGING' }))
    expect(screen.getByRole('button', { name: '标记为已确认' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '0-Token 剧本复测' })).toBeDisabled()
  })
})
