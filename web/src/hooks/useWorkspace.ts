import { useMemo } from 'react'

import type { WorkspaceOut } from '@/api/types'
import { normalizeRole, type Role } from '@/lib/permissions'
import { useAuthStore } from '@/stores/authStore'

export function useCurrentWorkspace(): WorkspaceOut | null {
  const currentWorkspaceId = useAuthStore((state) => state.currentWorkspaceId)
  const workspaces = useAuthStore((state) => state.workspaces)
  return useMemo(
    () => workspaces.find((workspace) => workspace.id === currentWorkspaceId) ?? null,
    [workspaces, currentWorkspaceId],
  )
}

export function useWorkspaceId(): string | null {
  return useAuthStore((state) => state.currentWorkspaceId)
}

/** Effective role: system admins always hold SYSTEM_ADMIN regardless of membership. */
export function useCurrentRole(): Role | null {
  const user = useAuthStore((state) => state.user)
  const workspace = useCurrentWorkspace()
  if (user?.is_system_admin) {
    return 'SYSTEM_ADMIN'
  }
  return normalizeRole(workspace?.role ?? null)
}
