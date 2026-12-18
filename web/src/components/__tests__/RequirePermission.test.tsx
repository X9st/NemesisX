import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { RequirePermission } from '@/components/RequirePermission'
import { setAuthRole } from '@/test/fixtures'

beforeEach(() => {
  setAuthRole('SECURITY_AUDITOR')
})

describe('RequirePermission', () => {
  it('缺少权限时渲染 fallback', () => {
    render(
      <RequirePermission permission="engagement:fork_branch" fallback={<span>无权限操作</span>}>
        <span>Fork 按钮</span>
      </RequirePermission>,
    )
    expect(screen.getByText('无权限操作')).toBeInTheDocument()
    expect(screen.queryByText('Fork 按钮')).not.toBeInTheDocument()
  })

  it('有权限时渲染子节点', () => {
    setAuthRole('WORKSPACE_OWNER')
    render(
      <RequirePermission permission="engagement:fork_branch" fallback={<span>无权限操作</span>}>
        <span>Fork 按钮</span>
      </RequirePermission>,
    )
    expect(screen.getByText('Fork 按钮')).toBeInTheDocument()
    expect(screen.queryByText('无权限操作')).not.toBeInTheDocument()
  })

  it('未提供 fallback 时显示默认提示并包含所需权限码', () => {
    render(
      <RequirePermission permission="playbook:execute_retest">
        <span>复测按钮</span>
      </RequirePermission>,
    )
    expect(screen.queryByText('复测按钮')).not.toBeInTheDocument()
    expect(screen.getByText(/playbook:execute_retest/)).toBeInTheDocument()
  })

  it('SYSTEM_ADMIN 视为拥有全部权限', () => {
    setAuthRole(null, { systemAdmin: true })
    render(
      <RequirePermission permission="vault:manage_secrets">
        <span>密钥库</span>
      </RequirePermission>,
    )
    expect(screen.getByText('密钥库')).toBeInTheDocument()
  })
})
