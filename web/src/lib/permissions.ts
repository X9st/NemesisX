/** RBAC mirror of the control plane permission matrix (docs/02 §2.2). */

export const PERMISSIONS = [
  'workspace:read',
  'workspace:update',
  'workspace:delete',
  'workspace:manage_members',
  'member:read',
  'audit:read',
  'asset:read',
  'asset:write',
  'vault:manage_secrets',
  'engagement:create_and_run',
  'engagement:switch_active_mode',
  'engagement:fork_branch',
  'finding:triage_status',
  'playbook:execute_retest',
  'evidence:export_raw',
  'extension:manage',
] as const

export type Permission = (typeof PERMISSIONS)[number]

export const ROLES = [
  'SYSTEM_ADMIN',
  'WORKSPACE_OWNER',
  'REDTEAM_OPERATOR',
  'SECURITY_AUDITOR',
] as const

export type Role = (typeof ROLES)[number]

const ALL_PERMISSIONS: readonly Permission[] = PERMISSIONS

const OPERATOR_PERMISSIONS: readonly Permission[] = [
  'workspace:read',
  'member:read',
  'asset:read',
  'asset:write',
  'engagement:create_and_run',
  'engagement:switch_active_mode',
  'engagement:fork_branch',
  'finding:triage_status',
  'playbook:execute_retest',
  'evidence:export_raw',
  'extension:manage',
]

const AUDITOR_PERMISSIONS: readonly Permission[] = [
  'workspace:read',
  'member:read',
  'audit:read',
  'asset:read',
  'evidence:export_raw',
]

const ALL_SET: ReadonlySet<Permission> = new Set(ALL_PERMISSIONS)
const OPERATOR_SET: ReadonlySet<Permission> = new Set(OPERATOR_PERMISSIONS)
const AUDITOR_SET: ReadonlySet<Permission> = new Set(AUDITOR_PERMISSIONS)
const EMPTY_SET: ReadonlySet<Permission> = new Set()

const ROLE_PERMISSION_SETS: Record<Exclude<Role, 'SYSTEM_ADMIN'>, ReadonlySet<Permission>> = {
  WORKSPACE_OWNER: ALL_SET,
  REDTEAM_OPERATOR: OPERATOR_SET,
  SECURITY_AUDITOR: AUDITOR_SET,
}

export function isRole(value: unknown): value is Role {
  return typeof value === 'string' && (ROLES as readonly string[]).includes(value)
}

export function normalizeRole(role: string | null | undefined): Role | null {
  return isRole(role) ? role : null
}

export function permissionsForRole(role: string | null | undefined): ReadonlySet<Permission> {
  const normalized = normalizeRole(role)
  if (!normalized) {
    return EMPTY_SET
  }
  if (normalized === 'SYSTEM_ADMIN') {
    return ALL_SET
  }
  return ROLE_PERMISSION_SETS[normalized]
}

export function hasPermission(
  role: string | null | undefined,
  permission: Permission,
): boolean {
  return permissionsForRole(role).has(permission)
}

export function roleLabel(role: string | null | undefined): string {
  switch (role) {
    case 'SYSTEM_ADMIN':
      return '系统管理员'
    case 'WORKSPACE_OWNER':
      return '工作空间所有者'
    case 'REDTEAM_OPERATOR':
      return '红队操作员'
    case 'SECURITY_AUDITOR':
      return '安全审计员'
    default:
      return '无角色'
  }
}
