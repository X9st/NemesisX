import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const routeState = vi.hoisted(() => ({ pathname: '/engagements' }))

vi.mock('@tanstack/react-router', async () => {
  const React = await import('react')
  return {
    Link: ({
      children,
      className,
      'aria-label': ariaLabel,
    }: {
      children?: import('react').ReactNode
      className?: string
      'aria-label'?: string
    }) => React.createElement('a', { href: '#', className, 'aria-label': ariaLabel }, children),
    useRouterState: ({ select }: { select: (state: unknown) => unknown }) =>
      select({ location: { pathname: routeState.pathname } }),
  }
})
vi.mock('@/api/workspaces', () => ({ listWorkspaces: vi.fn(async () => []) }))
vi.mock('@/components/WorkspaceSwitcher', () => ({
  WorkspaceSwitcher: () => <div data-testid="workspace-switcher" />,
}))
vi.mock('@/components/UserMenu', () => ({
  UserMenu: () => <div data-testid="user-menu" />,
}))
vi.mock('@/components/CommandPalette', () => ({
  CommandPalette: () => <div data-testid="command-palette" />,
}))
vi.mock('@/components/ui/Toaster', () => ({ Toaster: () => null }))

import { AppShell } from '@/components/AppShell'
import { useLayoutStore } from '@/stores/layoutStore'

function renderShell(pathname: string) {
  routeState.pathname = pathname
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <AppShell>
        <div data-testid="page-content">content</div>
      </AppShell>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  useLayoutStore.setState({
    theme: 'dark',
    sidebarCollapsed: false,
    outlineCollapsed: false,
    workbenchViewMode: 'conversation',
  })
})

describe('AppShell 全局外壳', () => {
  it('进入任务详情页时隐藏全局顶部导航栏，仅保留任务内容与全局命令面板', () => {
    const { container } = renderShell('/engagements/eng-1')
    expect(
      container.querySelector('[data-workbench-immersive="true"]'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('banner')).not.toBeInTheDocument()
    expect(screen.queryByTestId('workspace-switcher')).not.toBeInTheDocument()
    expect(screen.queryByTestId('user-menu')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('打开命令面板（Ctrl+K）')).not.toBeInTheDocument()
    expect(screen.getByTestId('page-content')).toBeInTheDocument()
    expect(screen.getByLabelText('主导航')).toBeInTheDocument()
    // Global command palette remains mounted for Cmd+K.
    expect(screen.getByTestId('command-palette')).toBeInTheDocument()
  })

  it('普通列表/管理页仍显示完整的全局顶部导航栏', () => {
    const { container } = renderShell('/engagements')
    expect(container.querySelector('.workbench-light')).toBeInTheDocument()
    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(screen.getByTestId('workspace-switcher')).toBeInTheDocument()
    expect(screen.getByTestId('user-menu')).toBeInTheDocument()
    expect(screen.getByLabelText('打开命令面板（Ctrl+K）')).toBeInTheDocument()
    expect(screen.getByTestId('command-palette')).toBeInTheDocument()
  })
})
