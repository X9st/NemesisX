import { useMemo } from 'react'

import { permissionsForRole, type Permission, type Role } from '@/lib/permissions'
import { useCurrentRole } from '@/hooks/useWorkspace'

export interface PermissionsApi {
  role: Role | null
  permissions: ReadonlySet<Permission>
  can: (permission: Permission) => boolean
}

export function usePermissions(): PermissionsApi {
  const role = useCurrentRole()
  return useMemo(() => {
    const permissions = permissionsForRole(role)
    return {
      role,
      permissions,
      can: (permission: Permission) => permissions.has(permission),
    }
  }, [role])
}
