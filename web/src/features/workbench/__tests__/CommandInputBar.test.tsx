import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import {
  CommandInputBar,
  type CommandMentionOption,
} from '@/features/workbench/components/CommandInputBar'

const PLACEHOLDER =
  '向当前任务发送指令，调整测试重点或补充背景信息（支持输入 @ 引用资产或漏洞）...'

const mentions: CommandMentionOption[] = [
  { id: 'asset:asset-1', kind: 'asset', label: 'https://target.example', hint: 'Web 应用' },
  { id: 'finding:finding-1', kind: 'finding', label: '订单查询接口 SQL 注入', hint: '高危' },
]

describe('CommandInputBar 任务指挥输入框', () => {
  it('展示占位提示，Enter 提交并清空，草稿状态展示启动提示', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="DRAFT" mentions={mentions} onSubmit={onSubmit} />)

    const input = screen.getByPlaceholderText(PLACEHOLDER)
    expect(screen.getByText('发送后将携带该指令立即启动任务')).toBeInTheDocument()
    const send = screen.getByRole('button', { name: '发送指令' })
    expect(send).toBeDisabled()

    fireEvent.change(input, { target: { value: '重点检查订单接口的越权访问' } })
    expect(send).toBeEnabled()
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith('重点检查订单接口的越权访问'),
    )
    await waitFor(() => expect(input).toHaveValue(''))
    expect(send).toBeDisabled()
  })

  it('提交失败时保留输入内容', async () => {
    const onSubmit = vi.fn().mockResolvedValue(false)
    render(<CommandInputBar status="RUNNING" mentions={[]} onSubmit={onSubmit} />)
    expect(screen.getByText('将以人工干预节点注入当前探索路径')).toBeInTheDocument()
    expect(screen.queryByText(/HUMAN_INTERVENTION/)).not.toBeInTheDocument()
    const input = screen.getByLabelText('任务指挥输入框')
    fireEvent.change(input, { target: { value: '检查导出接口' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith('检查导出接口'))
    expect(input).toHaveValue('检查导出接口')
  })

  it('输入 @ 弹出资产/漏洞引用列表并插入可读标签', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="RUNNING" mentions={mentions} onSubmit={onSubmit} />)
    const input = screen.getByLabelText('任务指挥输入框')

    fireEvent.change(input, { target: { value: '结合 @' } })
    await screen.findByRole('listbox', { name: '引用资产或漏洞' })
    expect(
      screen.getByRole('option', { name: /target\.example/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('option', { name: /订单查询接口 SQL 注入/ }),
    ).toBeInTheDocument()

    fireEvent.change(input, { target: { value: '结合 @SQL' } })
    expect(
      screen.queryByRole('option', { name: /target\.example/ }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('option', { name: /订单查询接口 SQL 注入/ }),
    ).toBeInTheDocument()
    fireEvent.change(input, { target: { value: '结合 @' } })

    fireEvent.click(screen.getByRole('option', { name: /订单查询接口 SQL 注入/ }))
    expect(input).toHaveValue('结合 @[漏洞] 订单查询接口 SQL 注入 ')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()

    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith('结合 @[漏洞] 订单查询接口 SQL 注入'),
    )
  })

  it('禁用态展示原因并阻止提交', () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(
      <CommandInputBar
        status="COMPLETED"
        mentions={mentions}
        disabled
        disabledReason="任务已结束，无法发送指挥指令"
        onSubmit={onSubmit}
      />,
    )
    const input = screen.getByLabelText('任务指挥输入框')
    expect(input).toBeDisabled()
    expect(screen.getByRole('button', { name: '发送指令' })).toBeDisabled()
    expect(screen.getByText('任务已结束，无法发送指挥指令')).toBeInTheDocument()
  })
})
