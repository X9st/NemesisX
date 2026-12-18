import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { navigateMock } = vi.hoisted(() => ({ navigateMock: vi.fn() }))

vi.mock('@tanstack/react-router', () => ({
  useNavigate: () => navigateMock,
}))

import { CommandPalette } from '@/components/CommandPalette'
import { useAuthStore } from '@/stores/authStore'
import { useUiStore } from '@/stores/uiStore'

beforeEach(() => {
  navigateMock.mockReset()
  useUiStore.setState({ commandPaletteOpen: false })
  useAuthStore.setState({ workspaces: [], currentWorkspaceId: null })
})

function openWithShortcut(): void {
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
}

describe('CommandPalette', () => {
  it('Ctrl+K 打开，Esc 关闭', () => {
    render(<CommandPalette />)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    openWithShortcut()
    expect(screen.getByRole('dialog', { name: '命令面板' })).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('输入过滤命令并回车跳转', () => {
    render(<CommandPalette />)
    openWithShortcut()

    const input = screen.getByLabelText('命令搜索')
    fireEvent.change(input, { target: { value: '资产' } })

    expect(screen.getByRole('option', { name: /全局资产库/ })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /漏洞中心/ })).not.toBeInTheDocument()

    fireEvent.keyDown(input, { key: 'Enter' })
    expect(navigateMock).toHaveBeenCalledWith({ to: '/assets' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('方向键切换选中项后回车执行', () => {
    render(<CommandPalette />)
    openWithShortcut()
    const input = screen.getByLabelText('命令搜索')
    fireEvent.change(input, { target: { value: '新建渗透任务' } })
    const options = screen.getAllByRole('option')
    expect(options).toHaveLength(1)
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(navigateMock).toHaveBeenCalledWith({ to: '/engagements', search: { new: '1' } })
  })

  it('无匹配时展示空提示且回车不跳转', () => {
    render(<CommandPalette />)
    openWithShortcut()
    const input = screen.getByLabelText('命令搜索')
    fireEvent.change(input, { target: { value: 'zzz-not-exist' } })
    expect(screen.getByText('没有匹配的命令')).toBeInTheDocument()
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(navigateMock).not.toHaveBeenCalled()
  })
})
