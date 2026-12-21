import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import {
  CommandInputBar,
  type CommandMentionOption,
} from '@/features/workbench/components/CommandInputBar'

const PLACEHOLDER =
  '向主 Agent 发送指令，调整测试重点或补充背景信息，支持上传附件或输入 @ 引用资产或漏洞...'

const mentions: CommandMentionOption[] = [
  { id: 'asset:asset-1', kind: 'asset', label: 'https://target.example', hint: 'Web 应用' },
  { id: 'finding:finding-1', kind: 'finding', label: '订单查询接口 SQL 注入', hint: '高危' },
]

function makeFile(name: string, content = 'hello', type = 'text/plain'): File {
  return new File([content], name, { type, lastModified: 1_700_000_000_000 })
}

function selectFiles(files: File[]): void {
  const input = screen.getByTestId('attachment-file-input')
  fireEvent.change(input, { target: { files } })
}

function attachmentNames(): string[] {
  return screen.queryAllByTestId('pending-attachment').map((pill) => {
    const titleElement = pill.querySelector('span[title]')
    return titleElement?.getAttribute('title') ?? ''
  })
}

describe('CommandInputBar 主 Agent 全宽输入框', () => {
  it('全宽布局无 max-w-4xl 居中限制，Enter 提交 (text, files) 并清空，草稿状态展示启动提示', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="DRAFT" mentions={mentions} onSubmit={onSubmit} />)

    const bar = screen.getByTestId('command-input-bar')
    expect(bar.className).not.toContain('max-w-4xl')
    expect(bar.querySelectorAll('.max-w-4xl')).toHaveLength(0)
    const box = screen.getByTestId('command-input-box')
    expect(box).toHaveClass('w-full', 'min-h-[104px]', 'rounded-xl')
    expect(box.querySelectorAll('.max-w-4xl')).toHaveLength(0)

    const input = screen.getByPlaceholderText(PLACEHOLDER)
    expect(screen.getByText('发送后将携带该指令立即启动任务')).toBeInTheDocument()
    const send = screen.getByRole('button', { name: '发送指令' })
    expect(send).toBeDisabled()

    fireEvent.change(input, { target: { value: '重点检查订单接口的越权访问' } })
    expect(send).toBeEnabled()
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith('重点检查订单接口的越权访问', []),
    )
    await waitFor(() => expect(input).toHaveValue(''))
    expect(send).toBeDisabled()
  })

  it('Shift+Enter 不触发提交（保留换行）', () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="RUNNING" mentions={[]} onSubmit={onSubmit} />)
    const input = screen.getByLabelText('任务指挥输入框')
    fireEvent.change(input, { target: { value: '第一行' } })
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: true })
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('提交失败时保留输入内容，RUNNING 状态说明注入主 Agent 会话', async () => {
    const onSubmit = vi.fn().mockResolvedValue(false)
    render(<CommandInputBar status="RUNNING" mentions={[]} onSubmit={onSubmit} />)
    expect(screen.getByText('将以人工干预节点注入主 Agent 会话')).toBeInTheDocument()
    expect(screen.queryByText(/HUMAN_INTERVENTION/)).not.toBeInTheDocument()
    const input = screen.getByLabelText('任务指挥输入框')
    fireEvent.change(input, { target: { value: '检查导出接口' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith('检查导出接口', []))
    expect(input).toHaveValue('检查导出接口')
  })

  it('输入 @ 弹出资产/漏洞引用列表并插入可读标签；@ 按钮可在光标处插入 @ 并打开列表', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="RUNNING" mentions={mentions} onSubmit={onSubmit} />)
    const input = screen.getByLabelText('任务指挥输入框')

    fireEvent.change(input, { target: { value: '结合 @' } })
    await screen.findByRole('listbox', { name: '引用资产或漏洞' })
    expect(screen.getByRole('option', { name: /target\.example/ })).toBeInTheDocument()
    expect(
      screen.getByRole('option', { name: /订单查询接口 SQL 注入/ }),
    ).toBeInTheDocument()

    fireEvent.change(input, { target: { value: '结合 @SQL' } })
    expect(screen.queryByRole('option', { name: /target\.example/ })).not.toBeInTheDocument()
    expect(
      screen.getByRole('option', { name: /订单查询接口 SQL 注入/ }),
    ).toBeInTheDocument()
    fireEvent.change(input, { target: { value: '结合 @' } })

    fireEvent.click(screen.getByRole('option', { name: /订单查询接口 SQL 注入/ }))
    expect(input).toHaveValue('结合 @[漏洞] 订单查询接口 SQL 注入 ')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()

    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith('结合 @[漏洞] 订单查询接口 SQL 注入', []),
    )

    fireEvent.click(screen.getByRole('button', { name: '引用资产或漏洞' }))
    expect(input).toHaveValue('@')
    expect(await screen.findByRole('listbox', { name: '引用资产或漏洞' })).toBeInTheDocument()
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

  it('点击回形针触发文件选择，选中文件显示附件胶囊，可移除，仅附件也能发送默认指令', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="RUNNING" mentions={mentions} onSubmit={onSubmit} />)
    const fileInput = screen.getByTestId('attachment-file-input') as HTMLInputElement
    const clickSpy = vi.spyOn(fileInput, 'click').mockImplementation(() => undefined)
    fireEvent.click(screen.getByRole('button', { name: '上传附件' }))
    expect(clickSpy).toHaveBeenCalledTimes(1)

    const har = makeFile('orders.har', '{"log":1}', 'application/json')
    selectFiles([har])
    const pill = await screen.findByTestId('pending-attachment')
    expect(pill).toHaveTextContent('orders.har')
    expect(pill).toHaveTextContent('9 B')

    const send = screen.getByRole('button', { name: '发送指令' })
    expect(send).toBeEnabled()
    fireEvent.click(send)
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith('请分析所附文件并继续当前任务', [har]),
    )
    await waitFor(() => expect(screen.queryByTestId('pending-attachment')).not.toBeInTheDocument())

    selectFiles([makeFile('cookies.txt', 'sid=abc')])
    await screen.findByTestId('pending-attachment')
    fireEvent.click(screen.getByRole('button', { name: '移除附件 cookies.txt' }))
    expect(screen.queryByTestId('pending-attachment')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '发送指令' })).toBeDisabled()
  })

  it('校验扩展名与 20MB 上限：拒绝 .exe 与超大文件并展示 role=alert，随后有效添加会清除错误', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="RUNNING" mentions={[]} onSubmit={onSubmit} />)

    selectFiles([makeFile('payload.exe', 'MZ')])
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('不支持的文件类型：payload.exe')
    expect(screen.queryByTestId('pending-attachment')).not.toBeInTheDocument()

    const huge = makeFile('big.zip', 'x', 'application/zip')
    Object.defineProperty(huge, 'size', { value: 21 * 1024 * 1024 })
    selectFiles([huge])
    expect(await screen.findByRole('alert')).toHaveTextContent('超过 20 MB 上限')
    expect(screen.queryByTestId('pending-attachment')).not.toBeInTheDocument()

    const valid = makeFile('scan.csv', 'a,b')
    selectFiles([valid, makeFile('scan.csv', 'a,b')])
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getAllByTestId('pending-attachment')).toHaveLength(1)
    expect(attachmentNames()).toEqual(['scan.csv'])
  })

  it('支持拖拽上传（dragover 高亮）与粘贴截图文件（自动重命名为 pasted-*.png）', async () => {
    const onSubmit = vi.fn().mockResolvedValue(true)
    render(<CommandInputBar status="RUNNING" mentions={[]} onSubmit={onSubmit} />)
    const box = screen.getByTestId('command-input-box')

    fireEvent.dragOver(box, { dataTransfer: { files: [] } })
    expect(box).toHaveClass('border-slate-400', 'bg-slate-50', 'ring-2')
    const dropped = makeFile('notes.md', '# notes', 'text/markdown')
    fireEvent.drop(box, { dataTransfer: { files: [dropped] } })
    await screen.findByTestId('pending-attachment')
    expect(attachmentNames()).toEqual(['notes.md'])
    expect(box).not.toHaveClass('border-slate-400')

    const input = screen.getByLabelText('任务指挥输入框')
    fireEvent.paste(input, {
      clipboardData: { files: [makeFile('image.png', 'png-bytes', 'image/png')] },
    })
    await waitFor(() => expect(screen.getAllByTestId('pending-attachment')).toHaveLength(2))
    const names = attachmentNames()
    expect(names[0]).toBe('notes.md')
    expect(names[1]).toMatch(/^pasted-\d+\.png$/)

    fireEvent.change(input, { target: { value: '看这两个文件' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith('看这两个文件', [
        dropped,
        expect.objectContaining({ name: expect.stringMatching(/^pasted-\d+\.png$/) }),
      ]),
    )
  })

  it('发送失败时保留已选附件', async () => {
    const onSubmit = vi.fn().mockResolvedValue(false)
    render(<CommandInputBar status="RUNNING" mentions={[]} onSubmit={onSubmit} />)
    const file = makeFile('capture.json', '{}', 'application/json')
    selectFiles([file])
    await screen.findByTestId('pending-attachment')
    fireEvent.click(screen.getByRole('button', { name: '发送指令' }))
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith('请分析所附文件并继续当前任务', [file]),
    )
    expect(screen.getByTestId('pending-attachment')).toHaveTextContent('capture.json')
  })
})
