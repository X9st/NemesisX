import { useEffect, type ReactNode } from 'react'
import { Link, useRouterState } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import {
  BookOpen,
  Boxes,
  Bug,
  Command,
  Cpu,
  LayoutDashboard,
  Moon,
  Settings,
  Sun,
  Swords,
  type LucideIcon,
} from 'lucide-react'

import { listWorkspaces } from '@/api/workspaces'
import { CommandPalette } from '@/components/CommandPalette'
import { UserMenu } from '@/components/UserMenu'
import { WorkspaceSwitcher } from '@/components/WorkspaceSwitcher'
import { Toaster } from '@/components/ui/Toaster'
import { useAuthStore } from '@/stores/authStore'
import { useLayoutStore } from '@/stores/layoutStore'
import { useUiStore } from '@/stores/uiStore'

type NavPath = '/' | '/engagements' | '/assets' | '/findings' | '/playbooks' | '/runners' | '/settings'

interface NavItem {
  to: NavPath
  label: string
  icon: LucideIcon
}

const NAV_ITEMS: readonly NavItem[] = [
  { to: '/', label: '总览', icon: LayoutDashboard },
  { to: '/engagements', label: '战役', icon: Swords },
  { to: '/assets', label: '资产', icon: Boxes },
  { to: '/findings', label: '漏洞', icon: Bug },
  { to: '/playbooks', label: '剧本', icon: BookOpen },
  { to: '/runners', label: '节点', icon: Cpu },
  { to: '/settings', label: '设置', icon: Settings },
]

function isNavActive(pathname: string, to: NavPath): boolean {
  if (to === '/') {
    return pathname === '/'
  }
  return pathname === to || pathname.startsWith(`${to}/`)
}

interface AppShellProps {
  children: ReactNode
}

export function AppShell({ children }: AppShellProps) {
  const theme = useLayoutStore((state) => state.theme)
  const toggleTheme = useLayoutStore((state) => state.toggleTheme)
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  const token = useAuthStore((state) => state.token)
  const setWorkspaces = useAuthStore((state) => state.setWorkspaces)
  const openCommandPalette = useUiStore((state) => state.openCommandPalette)

  const workspacesQuery = useQuery({
    queryKey: ['workspaces'],
    queryFn: () => listWorkspaces(),
    enabled: Boolean(token),
    staleTime: 60_000,
  })

  useEffect(() => {
    if (workspacesQuery.data) {
      setWorkspaces(workspacesQuery.data)
    }
  }, [workspacesQuery.data, setWorkspaces])

  useEffect(() => {
    const root = document.documentElement
    root.classList.toggle('light', theme === 'light')
    root.style.colorScheme = theme
  }, [theme])

  const themeLabel = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-canvas text-ink">
      <aside
        aria-label="主导航"
        className="flex w-14 shrink-0 flex-col items-center border-r border-line bg-panel py-2"
      >
        <Link
          to="/"
          aria-label="NemesisX 总览"
          className="mb-3 flex size-9 items-center justify-center rounded-lg border border-accent/40 bg-accent-soft font-mono text-sm font-bold text-accent"
        >
          N
        </Link>
        <nav aria-label="模块导航" className="flex flex-col items-center gap-1">
          {NAV_ITEMS.map((item) => {
            const active = isNavActive(pathname, item.to)
            const Icon = item.icon
            return (
              <Link
                key={item.to}
                to={item.to}
                aria-label={item.label}
                title={item.label}
                aria-current={active ? 'page' : undefined}
                className={[
                  'relative flex size-10 items-center justify-center rounded-lg transition-colors duration-150',
                  active
                    ? 'bg-accent-soft text-accent'
                    : 'text-ink-muted hover:bg-panel-raised hover:text-ink',
                ].join(' ')}
              >
                {active ? (
                  <span
                    aria-hidden="true"
                    className="absolute top-2 bottom-2 -left-2 w-0.5 rounded-full bg-accent"
                  />
                ) : null}
                <Icon className="size-5" aria-hidden="true" />
              </Link>
            )
          })}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line bg-panel px-3">
          <Link
            to="/"
            className="font-mono text-xs font-bold tracking-[0.18em] text-ink"
            aria-label="NEMESISX 首页"
          >
            NEMESISX
          </Link>
          <span className="h-4 w-px bg-line" aria-hidden="true" />
          <WorkspaceSwitcher />

          <div className="flex min-w-0 flex-1 justify-center">
            <button
              type="button"
              onClick={openCommandPalette}
              aria-label="打开命令面板（Ctrl+K）"
              className="hidden h-8 w-full max-w-md items-center gap-2 rounded-md border border-line bg-canvas px-3 text-xs text-ink-subtle transition-colors duration-150 hover:border-line-strong hover:text-ink-muted lg:flex"
            >
              <Command className="size-3.5 shrink-0" aria-hidden="true" />
              <span className="flex-1 truncate text-left">搜索页面、操作或工作区…</span>
              <kbd className="rounded border border-line bg-panel px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
                ⌘K
              </kbd>
              <span className="font-mono text-[10px] text-ink-subtle">/</span>
              <kbd className="rounded border border-line bg-panel px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
                Ctrl+K
              </kbd>
            </button>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={themeLabel}
              title={themeLabel}
              className="flex size-8 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
            >
              {theme === 'dark' ? (
                <Sun className="size-4" aria-hidden="true" />
              ) : (
                <Moon className="size-4" aria-hidden="true" />
              )}
            </button>
            <UserMenu />
          </div>
        </header>

        <main className="min-w-0 flex-1 overflow-hidden bg-canvas">{children}</main>
      </div>

      <CommandPalette />
      <Toaster />
    </div>
  )
}
