import type { ReactNode } from 'react'

import { Notice } from '@/components/ui/Notice'
import { usePermissions } from '@/hooks/usePermissions'
import type { Permission } from '@/lib/permissions'

interface RequirePermissionProps {
  permission: Permission
  /** Rendered when the current role lacks the permission (defaults to a notice). */
  fallback?: ReactNode
  children: ReactNode
}

export function RequirePermission({ permission, fallback, children }: RequirePermissionProps) {
  const { can } = usePermissions()
  if (!can(permission)) {
    if (fallback !== undefined) {
      return <>{fallback}</>
    }
    return (
      <Notice tone="warn">
        当前角色无权执行此操作（需要 <span className="font-mono">{permission}</span> 权限）。
      </Notice>
    )
  }
  return <>{children}</>
}
