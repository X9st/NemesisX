import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { DeleteEngagementDialog } from '@/features/engagements/DeleteEngagementDialog'
import { makeEngagement } from '@/test/fixtures'

const engagement = makeEngagement({ id: 'eng-1', name: '订单系统评估' })

function renderDialog(
  overrides: Partial<Parameters<typeof DeleteEngagementDialog>[0]> = {},
) {
  const onConfirm = vi.fn()
  const onClose = vi.fn()
  const props: Parameters<typeof DeleteEngagementDialog>[0] = {
    open: true,
    engagement,
    loading: false,
    error: null,
    onClose,
    onConfirm,
    ...overrides,
  }
  const result = render(<DeleteEngagementDialog {...props} />)
  return { ...result, props, onConfirm, onClose }
}

describe('DeleteEngagementDialog 删除确认弹窗', () => {
  it('展示专属标题、说明与五项清理复选框及灰字说明', () => {
    renderDialog()
    const dialog = screen.getByRole('dialog', { name: '确认删除任务「订单系统评估」？' })
    expect(dialog).toHaveTextContent('删除后任务会从列表隐藏')
    expect(dialog).toHaveTextContent('同时清理关联数据')
    expect(within(dialog).queryByRole('img', { name: /警告/ })).not.toBeInTheDocument()
    expect(dialog.querySelector('.lucide-triangle-alert')).toBeNull()
    expect(dialog.className).toContain('rounded-2xl')

    for (const label of [
      '全部删除',
      '关联资产',
      '关联漏洞',
      '关联复测脚本',
      '漏洞证据与流量',
      '模型调用记录',
    ]) {
      expect(within(dialog).getByRole('checkbox', { name: label })).not.toBeChecked()
    }
    expect(
      within(dialog).getByText(
        '仅删除本任务独占资产；与其他任务共享的资产只解除关联，不会被误删。',
      ),
    ).toBeInTheDocument()
    expect(within(dialog).getByText('0/5')).toBeInTheDocument()
  })

  it('全部删除总开关可一键全选/取消，部分选中时呈现半选态', () => {
    const { onConfirm } = renderDialog()
    const master = screen.getByRole('checkbox', { name: '全部删除' }) as HTMLInputElement

    fireEvent.click(master)
    expect(master).toBeChecked()
    for (const label of ['关联资产', '关联漏洞', '关联复测脚本', '漏洞证据与流量', '模型调用记录']) {
      expect(screen.getByRole('checkbox', { name: label })).toBeChecked()
    }
    expect(screen.getByText('5/5')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('checkbox', { name: '关联复测脚本' }))
    expect(master).not.toBeChecked()
    expect(master.indeterminate).toBe(true)
    expect(screen.getByText('4/5')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '删除' }))
    expect(onConfirm).toHaveBeenCalledWith({
      delete_assets: true,
      delete_findings: true,
      delete_playbooks: false,
      delete_evidence: true,
      delete_llm_logs: true,
    })

    fireEvent.click(master)
    expect(master).toBeChecked()
    expect(screen.getByText('5/5')).toBeInTheDocument()
    fireEvent.click(master)
    expect(screen.getByText('0/5')).toBeInTheDocument()
  })

  it('取消、关闭与遮罩点击可关闭；加载态禁用操作并展示错误', () => {
    const first = renderDialog()
    fireEvent.click(screen.getByRole('button', { name: '取消' }))
    expect(first.onClose).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: '关闭对话框' }))
    expect(first.onClose).toHaveBeenCalledTimes(2)
    first.unmount()

    const second = renderDialog({ loading: true, error: '删除失败，请稍后重试' })
    expect(screen.getByText('删除失败，请稍后重试')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '删除' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '取消' })).toBeDisabled()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(second.onClose).not.toHaveBeenCalled()

    second.rerender(
      <DeleteEngagementDialog
        {...second.props}
        loading={false}
        error={null}
        open={false}
      />,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
