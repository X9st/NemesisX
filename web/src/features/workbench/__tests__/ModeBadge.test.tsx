import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { updateEngagementMock } = vi.hoisted(() => ({ updateEngagementMock: vi.fn() }))

vi.mock('@/api/engagements', () => ({
  updateEngagement: updateEngagementMock,
}))

import { ModeBadge } from '@/features/workbench/components/ModeBadge'
import { makeEngagement } from '@/test/fixtures'

beforeEach(() => {
  updateEngagementMock.mockReset()
})

describe('ModeBadge 模式切换确认', () => {
  it('点击主动验证先弹出确认框，取消不调用 API', () => {
    render(<ModeBadge engagementId="eng-1" mode="READ_ONLY" canSwitch />)

    fireEvent.click(screen.getByRole('button', { name: /切换为允许漏洞验证模式/ }))
    expect(screen.getByRole('dialog', { name: '切换为「允许漏洞验证」模式？' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '取消' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(updateEngagementMock).not.toHaveBeenCalled()
  })

  it('确认后调用 PATCH 更新 operation_mode 并回调 onChanged', async () => {
    const updated = makeEngagement({ operation_mode: 'ACTIVE_VERIFY' })
    updateEngagementMock.mockResolvedValue(updated)
    const onChanged = vi.fn()

    render(<ModeBadge engagementId="eng-1" mode="READ_ONLY" canSwitch onChanged={onChanged} />)

    fireEvent.click(screen.getByRole('button', { name: /切换为允许漏洞验证模式/ }))
    fireEvent.click(screen.getByRole('button', { name: '确认切换' }))

    await waitFor(() =>
      expect(updateEngagementMock).toHaveBeenCalledWith('eng-1', {
        operation_mode: 'ACTIVE_VERIFY',
      }),
    )
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(updated))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('没有权限时切换按钮禁用', () => {
    render(<ModeBadge engagementId="eng-1" mode="READ_ONLY" canSwitch={false} />)
    expect(screen.getByRole('button', { name: /切换为允许漏洞验证模式/ })).toBeDisabled()
  })

  it('API 失败时在对话框内展示错误', async () => {
    updateEngagementMock.mockRejectedValue(new Error('需要 engagement:switch_active_mode 权限'))
    render(<ModeBadge engagementId="eng-1" mode="READ_ONLY" canSwitch />)
    fireEvent.click(screen.getByRole('button', { name: /切换为允许漏洞验证模式/ }))
    fireEvent.click(screen.getByRole('button', { name: '确认切换' }))
    await waitFor(() =>
      expect(screen.getByText('需要 engagement:switch_active_mode 权限')).toBeInTheDocument(),
    )
  })
})
