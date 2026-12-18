import { useEffect, type ComponentType, type ReactNode } from 'react'
import { Link, useRouterState } from '@tanstack/react-router'

import {
  AssetIcon,
  ChevronDownIcon,
  CommandIcon,
  EngagementIcon,
  FindingIcon,
  MoonIcon,
  OverviewIcon,
  PanelLeftIcon,
  PlaybookIcon,
  RunnerIcon,
  SettingsIcon,
  SunIcon,
} from '@/components/icons'
import { useLayoutStore } from '@/stores/layoutStore'

type NavPath = '/' | '/engagements' | '/assets' | '/findings' | '/playbooks' | '/runners' | '/settings'

interface NavItem {
  to: NavPath
  label: string
  icon: ComponentType<{ className?: string }>
}

const NAV_ITEMS: readonly NavItem[] = [
  { to: '/', label: '总览', icon: OverviewIcon },
  { to: '/engagements', label: '战役', icon: EngagementIcon },
  { to: '/assets', label: '资产', icon: AssetIcon },
  { to: '/findings', label: '漏洞', icon: FindingIcon },
  { to: '/playbooks', label: '剧本', icon: PlaybookIcon },
  { to: '/runners', label: '节点', icon: RunnerIcon },
  { to: '/settings', label: '设置', icon: SettingsIcon },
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
  const sidebarCollapsed = useLayoutStore((state) => state.sidebarCollapsed)
  const toggleSidebar = useLayoutStore((state) => state.toggleSidebar)
  const pathname = useRouterState({ select: (state) => state.location.pathname })

  useEffect(() => {
    const root = document.documentElement
    root.classList.toggle('light', theme === 'light')
    root.style.colorScheme = theme
  }, [theme])

  const themeLabel = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'
  const sidebarLabel = sidebarCollapsed ? '展开导航栏' : '收起导航栏'

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-canvas text-ink">
      {!sidebarCollapsed && (
        <aside
          aria-label="主导航"
          className="flex w-14 shrink-0 flex-col items-center border-r border-line bg-panel py-3"
        >
          <Link
            to="/"
            aria-label="NemesisX 总览"
            className="mb-4 flex size-9 items-center justify-center rounded-lg border border-accent/40 bg-accent-soft font-mono text-sm font-bold text-accent"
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
                    'flex size-10 items-center justify-center rounded-lg transition-colors duration-150',
                    active
                      ? 'bg-accent-soft text-accent'
                      : 'text-ink-muted hover:bg-panel-raised hover:text-ink',
                  ].join(' ')}
                >
                  <Icon className="size-5" />
                </Link>
              )
            })}
          </nav>
        </aside>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line bg-panel px-3">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label={sidebarLabel}
              title={sidebarLabel}
              aria-pressed={sidebarCollapsed}
              className="flex size-8 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
            >
              <PanelLeftIcon className="size-4" />
            </button>
            <Link to="/" className="text-sm font-semibold tracking-tight text-ink">
              NemesisX
            </Link>
            <span className="hidden h-4 w-px bg-line sm:block" aria-hidden="true" />
            <div
              className="hidden h-8 items-center gap-2 rounded-md border border-line bg-panel-raised px-2.5 text-xs md:flex"
              role="status"
              aria-label="当前工作空间：default workspace"
              title="工作空间切换将在 Milestone 4 交付"
            >
              <span className="font-mono text-[11px] text-ink-subtle">WS</span>
              <span className="text-ink">default workspace</span>
              <ChevronDownIcon className="size-3.5 text-ink-subtle" />
            </div>
          </div>

          <div className="flex flex-1 justify-center">
            <div
              className="hidden h-8 w-full max-w-md items-center gap-2 rounded-md border border-line bg-canvas px-3 text-xs text-ink-subtle lg:flex"
              role="note"
              aria-label="命令面板快捷键：Ctrl 或 Command 加 K，功能将在 Milestone 4 交付"
              title="命令面板将在 Milestone 4 交付"
            >
              <CommandIcon className="size-4 shrink-0" />
              <span className="flex-1 truncate">快速跳转战役、检索资产、切换主题</span>
              <kbd className="rounded border border-line bg-panel px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
                Ctrl
              </kbd>
              <kbd className="rounded border border-line bg-panel px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
                K
              </kbd>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <span className="hidden items-center rounded border border-line bg-panel-raised px-2 py-1 font-mono text-[11px] tracking-wide text-ink-muted sm:inline-flex">
              WORKSPACE_OWNER
            </span>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={themeLabel}
              title={themeLabel}
              className="flex size-8 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
            >
              {theme === 'dark' ? <SunIcon className="size-4" /> : <MoonIcon className="size-4" />}
            </button>
          </div>
        </header>

        <main className="min-w-0 flex-1 overflow-y-auto bg-canvas">{children}</main>
      </div>
    </div>
  )
}
