import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from '@tanstack/react-router'
import {
  BookOpen,
  Boxes,
  Bug,
  Cpu,
  FolderOpen,
  LayoutDashboard,
  Layers,
  Moon,
  Plug,
  Plus,
  Search,
  Settings,
  Sparkles,
  Swords,
  type LucideIcon,
} from 'lucide-react'

import { useAuthStore } from '@/stores/authStore'
import { useLayoutStore } from '@/stores/layoutStore'
import { useUiStore } from '@/stores/uiStore'
import { cn } from '@/components/ui/cn'

interface CommandItem {
  id: string
  group: '导航' | '操作'
  label: string
  hint?: string
  keywords: string
  icon: LucideIcon
  run: () => void
}

export function CommandPalette() {
  const open = useUiStore((state) => state.commandPaletteOpen)
  const close = useUiStore((state) => state.closeCommandPalette)
  const navigate = useNavigate()
  const workspaces = useAuthStore((state) => state.workspaces)
  const currentWorkspaceId = useAuthStore((state) => state.currentWorkspaceId)
  const setWorkspace = useAuthStore((state) => state.setWorkspace)
  const toggleTheme = useLayoutStore((state) => state.toggleTheme)
  const [query, setQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent): void => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        useUiStore.getState().toggleCommandPalette()
      } else if (event.key === 'Escape') {
        useUiStore.getState().closeCommandPalette()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    if (open) {
      setQuery('')
      setActiveIndex(0)
      const timer = setTimeout(() => inputRef.current?.focus(), 0)
      return () => clearTimeout(timer)
    }
    return undefined
  }, [open])

  const commands = useMemo<CommandItem[]>(() => {
    type NavTarget =
      | '/'
      | '/engagements'
      | '/assets'
      | '/findings'
      | '/playbooks'
      | '/skills'
      | '/tools'
      | '/runners'
      | '/settings'
    const go = (to: NavTarget) => (): void => {
      close()
      navigate({ to })
    }
    const list: CommandItem[] = [
      { id: 'nav-dashboard', group: '导航', label: '总览', hint: '/', keywords: 'dashboard overview zonglan', icon: LayoutDashboard, run: go('/') },
      { id: 'nav-engagements', group: '导航', label: '渗透任务', hint: '/engagements', keywords: 'engagement zhanyi assessment task renwu', icon: Swords, run: go('/engagements') },
      { id: 'nav-assets', group: '导航', label: '全局资产库', hint: '/assets', keywords: 'asset zichan inventory', icon: Boxes, run: go('/assets') },
      { id: 'nav-findings', group: '导航', label: '漏洞中心', hint: '/findings', keywords: 'finding loudong vuln', icon: Bug, run: go('/findings') },
      { id: 'nav-playbooks', group: '导航', label: '复测脚本库', hint: '/playbooks', keywords: 'playbook juben script jiaben retest fuce', icon: BookOpen, run: go('/playbooks') },
      { id: 'nav-skills', group: '导航', label: '技能库', hint: '/skills', keywords: 'skill jineng ku methodology waibu daoru', icon: Sparkles, run: go('/skills') },
      { id: 'nav-tools', group: '导航', label: '工具与 MCP', hint: '/tools', keywords: 'tool mcp plug gongju zidingyi shapan', icon: Plug, run: go('/tools') },
      { id: 'nav-runners', group: '导航', label: '扫描节点', hint: '/runners', keywords: 'runner jiedian node saomiao', icon: Cpu, run: go('/runners') },
      { id: 'nav-settings', group: '导航', label: '系统与工作空间设置', hint: '/settings', keywords: 'settings shezhi workspace member vault', icon: Settings, run: go('/settings') },
      {
        id: 'action-new-engagement',
        group: '操作',
        label: '新建渗透任务',
        hint: '/engagements?new=1',
        keywords: 'create engagement xinjian zhanyi renwu',
        icon: Plus,
        run: () => {
          close()
          navigate({ to: '/engagements', search: { new: '1' } })
        },
      },
      {
        id: 'action-restore-archive',
        group: '操作',
        label: '导入任务包 (.nmx)',
        hint: '/engagements?restore=1',
        keywords: 'restore archive huifu daoru renwubao guidang nmx',
        icon: FolderOpen,
        run: () => {
          close()
          navigate({ to: '/engagements', search: { restore: '1' } })
        },
      },
      {
        id: 'action-theme',
        group: '操作',
        label: '切换主题（深色 / 浅色）',
        keywords: 'theme dark light zhuti',
        icon: Moon,
        run: () => {
          toggleTheme()
          close()
        },
      },
    ]
    for (const workspace of workspaces) {
      list.push({
        id: `workspace-${workspace.id}`,
        group: '操作',
        label: `切换工作区：${workspace.name}`,
        hint: workspace.id === currentWorkspaceId ? '当前' : workspace.slug,
        keywords: `workspace gongzuoqu ${workspace.name} ${workspace.slug}`,
        icon: Layers,
        run: () => {
          setWorkspace(workspace.id)
          close()
        },
      })
    }
    return list
  }, [close, currentWorkspaceId, navigate, setWorkspace, toggleTheme, workspaces])

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    if (!needle) {
      return commands
    }
    return commands.filter((item) =>
      `${item.label} ${item.keywords} ${item.hint ?? ''}`.toLowerCase().includes(needle),
    )
  }, [commands, query])

  const safeIndex = filtered.length === 0 ? 0 : Math.min(activeIndex, filtered.length - 1)

  if (!open) {
    return null
  }

  const runActive = (): void => {
    const item = filtered[safeIndex]
    if (item) {
      item.run()
    }
  }

  const onInputKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>): void => {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActiveIndex((index) => (filtered.length === 0 ? 0 : (index + 1) % filtered.length))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActiveIndex((index) =>
        filtered.length === 0 ? 0 : (index - 1 + filtered.length) % filtered.length,
      )
    } else if (event.key === 'Enter') {
      event.preventDefault()
      runActive()
    } else if (event.key === 'Escape') {
      event.preventDefault()
      close()
    }
  }

  return createPortal(
    <div
      className="workbench-light fixed inset-0 z-[70] flex items-start justify-center bg-black/60 p-4 pt-[12vh]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          close()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="命令面板"
        className="w-full max-w-xl overflow-hidden rounded-xl border border-line bg-panel shadow-2xl"
      >
        <div className="flex items-center gap-2.5 border-b border-line px-4">
          <Search className="size-[18px] shrink-0 text-ink-muted" aria-hidden="true" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setActiveIndex(0)
            }}
            onKeyDown={onInputKeyDown}
            placeholder="搜索页面、操作或工作区…"
            aria-label="命令搜索"
            className="h-12 flex-1 bg-transparent text-base text-ink outline-none placeholder:text-ink-subtle"
          />
          <kbd className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[12px] text-ink-subtle">
            Esc
          </kbd>
        </div>
        <ul role="listbox" aria-label="命令列表" className="max-h-80 overflow-y-auto py-1">
          {filtered.length === 0 ? (
            <li className="px-4 py-8 text-center text-sm text-ink-muted">没有匹配的命令</li>
          ) : (
            filtered.map((item, index) => {
              const Icon = item.icon
              const active = index === safeIndex
              return (
                <li key={item.id} role="presentation">
                  <button
                    type="button"
                    role="option"
                    aria-selected={active}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={item.run}
                    className={cn(
                      'flex w-full items-center gap-2.5 px-4 py-2.5 text-left text-sm transition-colors duration-150',
                      active ? 'bg-accent-soft text-ink' : 'text-ink-muted hover:text-ink',
                    )}
                  >
                    <Icon
                      className={cn('size-[18px] shrink-0', active ? 'text-accent' : 'text-ink-muted')}
                      aria-hidden="true"
                    />
                    <span className="min-w-0 flex-1 truncate">{item.label}</span>
                    {item.hint ? (
                      <span className="shrink-0 font-mono text-[13px] text-ink-subtle">
                        {item.hint}
                      </span>
                    ) : null}
                    <span className="shrink-0 rounded bg-panel-raised px-1.5 text-[12px] text-ink-subtle">
                      {item.group}
                    </span>
                  </button>
                </li>
              )
            })
          )}
        </ul>
        <div className="flex items-center gap-3 border-t border-line px-4 py-2.5 font-mono text-[12px] text-ink-subtle">
          <span>↑↓ 选择</span>
          <span>Enter 执行</span>
          <span>Esc 关闭</span>
        </div>
      </div>
    </div>,
    document.body,
  )
}
