import { describe, expect, it } from 'vitest'

import { hasPermission, permissionsForRole, PERMISSIONS } from '@/lib/permissions'

describe('RBAC 权限矩阵', () => {
  it('SYSTEM_ADMIN 拥有全部权限', () => {
    const permissions = permissionsForRole('SYSTEM_ADMIN')
    expect(permissions.size).toBe(PERMISSIONS.length)
    for (const permission of PERMISSIONS) {
      expect(hasPermission('SYSTEM_ADMIN', permission)).toBe(true)
    }
  })

  it('WORKSPACE_OWNER 拥有全部权限', () => {
    expect(permissionsForRole('WORKSPACE_OWNER').size).toBe(PERMISSIONS.length)
    expect(hasPermission('WORKSPACE_OWNER', 'workspace:delete')).toBe(true)
    expect(hasPermission('WORKSPACE_OWNER', 'vault:manage_secrets')).toBe(true)
  })

  it('REDTEAM_OPERATOR 可创建渗透任务 / 新建分支 / 复测，但不可管理成员与凭证', () => {
    expect(hasPermission('REDTEAM_OPERATOR', 'engagement:create_and_run')).toBe(true)
    expect(hasPermission('REDTEAM_OPERATOR', 'engagement:switch_active_mode')).toBe(true)
    expect(hasPermission('REDTEAM_OPERATOR', 'engagement:fork_branch')).toBe(true)
    expect(hasPermission('REDTEAM_OPERATOR', 'finding:triage_status')).toBe(true)
    expect(hasPermission('REDTEAM_OPERATOR', 'playbook:execute_retest')).toBe(true)
    expect(hasPermission('REDTEAM_OPERATOR', 'workspace:manage_members')).toBe(false)
    expect(hasPermission('REDTEAM_OPERATOR', 'vault:manage_secrets')).toBe(false)
    expect(hasPermission('REDTEAM_OPERATOR', 'audit:read')).toBe(false)
  })

  it('SECURITY_AUDITOR 被拒绝新建分支 / 复测 / 模式切换，但可读审计与导出证据', () => {
    expect(hasPermission('SECURITY_AUDITOR', 'engagement:fork_branch')).toBe(false)
    expect(hasPermission('SECURITY_AUDITOR', 'playbook:execute_retest')).toBe(false)
    expect(hasPermission('SECURITY_AUDITOR', 'engagement:switch_active_mode')).toBe(false)
    expect(hasPermission('SECURITY_AUDITOR', 'finding:triage_status')).toBe(false)
    expect(hasPermission('SECURITY_AUDITOR', 'audit:read')).toBe(true)
    expect(hasPermission('SECURITY_AUDITOR', 'evidence:export_raw')).toBe(true)
    expect(hasPermission('SECURITY_AUDITOR', 'workspace:read')).toBe(true)
  })

  it('未知或空角色没有任何权限', () => {
    expect(permissionsForRole(null).size).toBe(0)
    expect(permissionsForRole(undefined).size).toBe(0)
    expect(permissionsForRole('HACKER').size).toBe(0)
    expect(hasPermission(null, 'workspace:read')).toBe(false)
  })
})
