import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  getPlaybook: vi.fn(),
  listPlaybooks: vi.fn(),
  updatePlaybook: vi.fn(),
  deletePlaybook: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/playbooks', () => api)
vi.mock('@/stores/toastStore', () => toastMock)
vi.mock('@/components/MonacoEditor', async () => {
  const { createElement } = await import('react')
  return {
    MonacoEditor: ({
      value,
      onChange,
    }: {
      value?: string
      onChange?: (next?: string) => void
    }) =>
      createElement('textarea', {
        'aria-label': '脚本内容',
        value: value ?? '',
        onChange: (event: { target: { value: string } }) => onChange?.(event.target.value),
      }),
  }
})

import type { PlaybookOut } from '@/api/types'
import { PlaybookEditor } from '@/features/playbooks/PlaybookEditor'

const playbook: PlaybookOut = {
  id: 'pb-1',
  workspace_id: 'ws-1',
  finding_id: 'finding-12345678',
  format: 'NEMESIS_YAML',
  script_content: "version: '1'\nid: p\nsteps: []\n",
  version: 2,
  is_verified: true,
  last_run_status: 'FIXED',
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
}

beforeEach(() => {
  vi.clearAllMocks()
  api.updatePlaybook.mockResolvedValue({
    ...playbook,
    version: 3,
    is_verified: false,
    script_content: "version: '1'\nid: p\nsteps:\n  - replay: x\n",
  })
  api.deletePlaybook.mockResolvedValue(undefined)
})

describe('PlaybookEditor CRUD', () => {
  it('在线编辑 YAML 保存后更新版本与验证状态', async () => {
    const onSaved = vi.fn()
    render(<PlaybookEditor playbook={playbook} canEdit onSaved={onSaved} />)
    fireEvent.change(screen.getByLabelText('脚本内容'), {
      target: { value: "version: '1'\nid: p\nsteps:\n  - replay: x\n" },
    })
    const save = screen.getByRole('button', { name: '保存' })
    expect(save).toBeEnabled()
    fireEvent.click(save)
    await waitFor(() =>
      expect(api.updatePlaybook).toHaveBeenCalledWith('pb-1', {
        script_content: "version: '1'\nid: p\nsteps:\n  - replay: x\n",
      }),
    )
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(screen.getByText('v2')).toBeInTheDocument()
  })

  it('删除脚本需要二次确认，标题中包含脚本版本与关联漏洞', async () => {
    const onDeleted = vi.fn()
    render(<PlaybookEditor playbook={playbook} canEdit onSaved={vi.fn()} onDeleted={onDeleted} />)
    fireEvent.click(screen.getByRole('button', { name: '删除复测脚本' }))
    const dialog = await screen.findByRole('dialog', { name: '删除复测脚本' })
    expect(dialog).toHaveTextContent('v2')
    expect(dialog).toHaveTextContent('finding-')
    expect(api.deletePlaybook).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(api.deletePlaybook).toHaveBeenCalledWith('pb-1'))
    await waitFor(() => expect(onDeleted).toHaveBeenCalled())
  })

  it('SECURITY_AUDITOR（只读）不显示删除且无法保存', () => {
    render(<PlaybookEditor playbook={playbook} canEdit={false} onSaved={vi.fn()} />)
    expect(screen.queryByRole('button', { name: '删除复测脚本' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '保存' })).toBeDisabled()
  })
})
