import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Check, ChevronDown, Layers } from 'lucide-react'

import { useAuthStore } from '@/stores/authStore'
import { roleLabel } from '@/lib/permissions'
import { cn } from '@/components/ui/cn'

export function WorkspaceSwitcher() {
  const [open, setOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const workspaces = useAuthStore((state) => state.workspaces)
  const currentWorkspaceId = useAuthStore((state) => state.currentWorkspaceId)
  const setWorkspace = useAuthStore((state) => state.setWorkspace)
  const queryClient = useQueryClient()
  const current = workspaces.find((workspace) => workspace.id === currentWorkspaceId) ?? null

  useEffect(() => {
    if (!open) {
      return undefined
    }
    const onMouseDown = (event: MouseEvent): void => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  const select = (workspaceId: string): void => {
    if (workspaceId !== currentWorkspaceId) {
      setWorkspace(workspaceId)
      void queryClient.invalidateQueries()
    }
    setOpen(false)
  }

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="切换工作空间"
        onClick={() => setOpen((value) => !value)}
        className="flex h-8 max-w-56 items-center gap-2 rounded-md border border-line bg-panel-raised px-2.5 text-xs text-ink transition-colors duration-150 hover:border-line-strong"
      >
        <Layers className="size-3.5 shrink-0 text-ink-subtle" aria-hidden="true" />
        <span className="truncate">{current ? current.name : '选择工作空间'}</span>
        <ChevronDown className="size-3.5 shrink-0 text-ink-subtle" aria-hidden="true" />
      </button>

      {open ? (
        <div
          role="menu"
          aria-label="工作空间列表"
          className="absolute top-9 left-0 z-50 w-72 rounded-lg border border-line bg-panel p-1 shadow-xl"
        >
          {workspaces.length === 0 ? (
            <p className="px-2.5 py-3 text-xs text-ink-subtle">
              暂无工作空间，请前往「设置 → 工作区」创建。
            </p>
          ) : (
            workspaces.map((workspace) => {
              const active = workspace.id === currentWorkspaceId
              return (
                <button
                  key={workspace.id}
                  type="button"
                  role="menuitem"
                  onClick={() => select(workspace.id)}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-xs transition-colors duration-150',
                    active ? 'bg-accent-soft text-ink' : 'text-ink-muted hover:bg-panel-raised hover:text-ink',
                  )}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{workspace.name}</span>
                    <span className="mt-0.5 block truncate font-mono text-[10px] text-ink-subtle">
                      {workspace.slug} · {roleLabel(workspace.role)}
                    </span>
                  </span>
                  {active ? (
                    <Check className="size-3.5 shrink-0 text-accent" aria-hidden="true" />
                  ) : null}
                </button>
              )
            })
          )}
        </div>
      ) : null}
    </div>
  )
}
