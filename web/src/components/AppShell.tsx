import { useEffect, useRef, type ReactNode } from 'react'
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
  PanelLeftClose,
  PanelLeftOpen,
  Plug,
  Settings,
  Sparkles,
  Sun,
  Swords,
  type LucideIcon,
} from 'lucide-react'

import { listWorkspaces } from '@/api/workspaces'
import logoUrl from '@/assets/nemesisx-logo.png'
import { CommandPalette } from '@/components/CommandPalette'
import { UserMenu } from '@/components/UserMenu'
import { WorkspaceSwitcher } from '@/components/WorkspaceSwitcher'
import { cn } from '@/components/ui/cn'
import { Toaster } from '@/components/ui/Toaster'
import { useAuthStore } from '@/stores/authStore'
import { useLayoutStore } from '@/stores/layoutStore'
import { useUiStore } from '@/stores/uiStore'

type NavPath =
  | '/'
  | '/engagements'
  | '/assets'
  | '/findings'
  | '/playbooks'
  | '/skills'
  | '/tools'
  | '/runners'
  | '/settings'

interface NavItem {
  to: NavPath
  label: string
  icon: LucideIcon
}

interface NavGroup {
  title: string
  items: readonly NavItem[]
}

const NAV_GROUPS: readonly NavGroup[] = [
  {
    title: '核心功能',
    items: [
      { to: '/', label: '总览', icon: LayoutDashboard },
      { to: '/engagements', label: '渗透任务', icon: Swords },
      { to: '/assets', label: '资产库', icon: Boxes },
      { to: '/findings', label: '漏洞中心', icon: Bug },
      { to: '/playbooks', label: '脚本库', icon: BookOpen },
      { to: '/skills', label: '技能库', icon: Sparkles },
      { to: '/tools', label: '工具与 MCP', icon: Plug },
    ],
  },
  {
    title: '系统管理',
    items: [
      { to: '/runners', label: '扫描节点', icon: Cpu },
      { to: '/settings', label: '系统设置', icon: Settings },
    ],
  },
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
  const setSidebarCollapsed = useLayoutStore((state) => state.setSidebarCollapsed)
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

  // Entering the penetration workbench (/engagements/:eid) collapses the
  // sidebar by default to give the topology canvas maximum room; leaving
  // restores the user's previous preference unless they toggled manually.
  const isWorkbench = pathname.startsWith('/engagements/')
  const wasWorkbenchRef = useRef(false)
  const preWorkbenchCollapsedRef = useRef<boolean | null>(null)
  const manualToggleRef = useRef(false)

  useEffect(() => {
    if (isWorkbench && !wasWorkbenchRef.current) {
      manualToggleRef.current = false
      preWorkbenchCollapsedRef.current = useLayoutStore.getState().sidebarCollapsed
      if (!useLayoutStore.getState().sidebarCollapsed) {
        setSidebarCollapsed(true)
      }
    } else if (!isWorkbench && wasWorkbenchRef.current) {
      if (!manualToggleRef.current && preWorkbenchCollapsedRef.current === false) {
        setSidebarCollapsed(false)
      }
      preWorkbenchCollapsedRef.current = null
      manualToggleRef.current = false
    }
    wasWorkbenchRef.current = isWorkbench
  }, [isWorkbench, setSidebarCollapsed])

  const onToggleSidebar = (): void => {
    manualToggleRef.current = true
    toggleSidebar()
  }

  const themeLabel = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'
  const toggleLabel = sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-canvas text-ink">
      <aside
        aria-label="主导航"
        data-collapsed={sidebarCollapsed ? 'true' : 'false'}
        className={cn(
          'flex shrink-0 flex-col border-r border-line bg-panel py-2.5 transition-[width] duration-200 ease-out',
          sidebarCollapsed ? 'w-16 items-center px-2' : 'w-60 px-3',
        )}
      >
        <Link
          to="/"
          aria-label="NemesisX 总览"
          title={sidebarCollapsed ? 'NemesisX 总览' : undefined}
          className={cn(
            'mb-5 flex w-full items-center gap-2.5 rounded-lg',
            sidebarCollapsed ? 'justify-center' : 'px-1',
          )}
        >
          <img
            src={logoUrl}
            alt="NemesisX 标志"
            width={40}
            height={40}
            draggable={false}
            className="size-10 shrink-0 object-contain"
          />
          {!sidebarCollapsed ? (
            <span className="min-w-0">
              <span className="block font-mono text-sm leading-none font-bold tracking-[0.14em] text-ink">
                NEMESISX
              </span>
              <span className="mt-1 block text-xs font-medium text-ink-muted">安全渗透工作台</span>
            </span>
          ) : null}
        </Link>

        <nav aria-label="模块导航" className="flex w-full flex-1 flex-col gap-5 overflow-y-auto">
          {NAV_GROUPS.map((group, groupIndex) => (
            <div key={group.title} className="flex w-full flex-col gap-1">
              {sidebarCollapsed ? (
                groupIndex > 0 ? (
                  <div className="mx-auto my-1 h-px w-6 bg-line" aria-hidden="true" />
                ) : null
              ) : (
                <p className="mb-1.5 px-3 text-xs font-semibold tracking-[0.12em] text-ink-muted">
                  {group.title}
                </p>
              )}
              {group.items.map((item) => {
                const active = isNavActive(pathname, item.to)
                const Icon = item.icon
                return (
                  <Link
                    key={item.to}
                    to={item.to}
                    aria-label={item.label}
                    title={sidebarCollapsed ? item.label : undefined}
                    aria-current={active ? 'page' : undefined}
                    className={cn(
                      'relative flex h-10 items-center rounded-lg text-sm transition-colors duration-150',
                      sidebarCollapsed ? 'w-11 justify-center' : 'w-full gap-3 px-3',
                      active
                        ? 'bg-accent-soft font-semibold text-accent'
                        : 'font-medium text-ink-muted hover:bg-panel-raised hover:text-ink',
                    )}
                  >
                    {active ? (
                      <span
                        aria-hidden="true"
                        className="absolute top-2 bottom-2 -left-3 w-0.5 rounded-full bg-accent"
                      />
                    ) : null}
                    <Icon className="size-[18px] shrink-0" aria-hidden="true" />
                    {!sidebarCollapsed ? <span className="truncate">{item.label}</span> : null}
                  </Link>
                )
              })}
            </div>
          ))}
        </nav>

        <div className={cn('mt-4 w-full border-t border-line pt-2.5', sidebarCollapsed ? 'flex justify-center' : '')}>
          <button
            type="button"
            onClick={onToggleSidebar}
            aria-label={toggleLabel}
            aria-expanded={!sidebarCollapsed}
            title={toggleLabel}
            className={cn(
              'flex h-10 items-center rounded-lg text-sm font-medium text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink',
              sidebarCollapsed ? 'w-11 justify-center' : 'w-full gap-3 px-3',
            )}
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen className="size-[18px] shrink-0" aria-hidden="true" />
            ) : (
              <>
                <PanelLeftClose className="size-[18px] shrink-0" aria-hidden="true" />
                <span className="truncate">收起侧边栏</span>
              </>
            )}
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-panel px-4">
          <WorkspaceSwitcher />

          <div className="flex min-w-0 flex-1 justify-center">
            <button
              type="button"
              onClick={openCommandPalette}
              aria-label="打开命令面板（Ctrl+K）"
              className="hidden h-9 w-full max-w-lg items-center gap-2.5 rounded-md border border-line bg-canvas px-3.5 text-sm text-ink-subtle transition-colors duration-150 hover:border-line-strong hover:text-ink-muted lg:flex"
            >
              <Command className="size-4 shrink-0" aria-hidden="true" />
              <span className="flex-1 truncate text-left">搜索页面、操作或工作区…</span>
              <kbd className="rounded border border-line bg-panel px-1.5 py-0.5 font-mono text-[12px] text-ink-muted">
                ⌘K
              </kbd>
              <span className="font-mono text-[12px] text-ink-subtle">/</span>
              <kbd className="rounded border border-line bg-panel px-1.5 py-0.5 font-mono text-[12px] text-ink-muted">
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
              className="flex size-9 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
            >
              {theme === 'dark' ? (
                <Sun className="size-[18px]" aria-hidden="true" />
              ) : (
                <Moon className="size-[18px]" aria-hidden="true" />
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
