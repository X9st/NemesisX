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
      <Badge tone="neutral" className="hidden sm:inline-flex" title="当前工作空间角色">
        {roleLabel(role)}
      </Badge>
      <div ref={containerRef} className="relative">
        <button
          type="button"
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label="用户菜单"
          onClick={() => setOpen((value) => !value)}
          className="flex h-9 items-center gap-2 rounded-md border border-line bg-panel-raised px-3 text-sm text-ink transition-colors duration-150 hover:border-line-strong"
        >
          <CircleUser className="size-[18px] text-ink-muted" aria-hidden="true" />
          <span className="hidden max-w-32 truncate md:inline">
            {user?.display_name ?? user?.email ?? '未登录'}
          </span>
          <ChevronDown className="size-4 text-ink-muted" aria-hidden="true" />
        </button>
        {open ? (
          <div
            role="menu"
            aria-label="用户菜单"
            className="absolute top-10 right-0 z-50 w-72 rounded-lg border border-line bg-panel p-1 shadow-xl"
          >
            <div className="border-b border-line px-3 py-2.5">
              <p className="truncate text-sm font-medium text-ink">{user?.display_name ?? '—'}</p>
              <p className="mt-0.5 truncate font-mono text-[12px] text-ink-subtle">
                {user?.email ?? '—'}
              </p>
              <p className="mt-1 text-[13px] text-ink-muted">{roleLabel(role)}</p>
            </div>
            <button
              type="button"
              role="menuitem"
              onClick={logout}
              className="mt-1 flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm text-danger transition-colors duration-150 hover:bg-danger/10"
            >
              <LogOut className="size-4" aria-hidden="true" />
              退出登录
            </button>
          </div>
        ) : null}
      </div>
    </div>
  )
}
