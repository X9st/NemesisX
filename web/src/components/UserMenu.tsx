import { useEffect, useRef, useState } from 'react'
import { useNavigate } from '@tanstack/react-router'
import { useQueryClient } from '@tanstack/react-query'
import { ChevronDown, CircleUser, LogOut } from 'lucide-react'

import { Badge } from '@/components/ui/Badge'
import { useCurrentRole } from '@/hooks/useWorkspace'
import { roleLabel } from '@/lib/permissions'
import { useAuthStore } from '@/stores/authStore'
import { useEventStore } from '@/stores/eventStore'

export function UserMenu() {
  const [open, setOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const user = useAuthStore((state) => state.user)
  const role = useCurrentRole()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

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

  const logout = (): void => {
    useAuthStore.getState().logout()
    useEventStore.getState().reset(null)
    queryClient.clear()
    setOpen(false)
    void navigate({ to: '/login' })
  }

  return (
    <div className="flex items-center gap-2">
      <Badge tone="neutral" mono className="hidden sm:inline-flex" title="当前工作空间角色">
        {role ?? 'NO_ROLE'}
      </Badge>
      <div ref={containerRef} className="relative">
        <button
          type="button"
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label="用户菜单"
          onClick={() => setOpen((value) => !value)}
          className="flex h-8 items-center gap-1.5 rounded-md border border-line bg-panel-raised px-2 text-xs text-ink transition-colors duration-150 hover:border-line-strong"
        >
          <CircleUser className="size-4 text-ink-muted" aria-hidden="true" />
          <span className="hidden max-w-28 truncate md:inline">
            {user?.display_name ?? user?.email ?? '未登录'}
          </span>
          <ChevronDown className="size-3.5 text-ink-subtle" aria-hidden="true" />
        </button>
        {open ? (
          <div
            role="menu"
            aria-label="用户菜单"
            className="absolute top-9 right-0 z-50 w-60 rounded-lg border border-line bg-panel p-1 shadow-xl"
          >
            <div className="border-b border-line px-2.5 py-2">
              <p className="truncate text-xs font-medium text-ink">{user?.display_name ?? '—'}</p>
              <p className="mt-0.5 truncate font-mono text-[10px] text-ink-subtle">
                {user?.email ?? '—'}
              </p>
              <p className="mt-1 text-[11px] text-ink-muted">{roleLabel(role)}</p>
            </div>
            <button
              type="button"
              role="menuitem"
              onClick={logout}
              className="mt-1 flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-xs text-danger transition-colors duration-150 hover:bg-danger/10"
            >
              <LogOut className="size-3.5" aria-hidden="true" />
              退出登录
            </button>
          </div>
        ) : null}
      </div>
    </div>
  )
}
