import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash, UserPlus } from 'lucide-react'

import { addMember, listMembers, removeMember, updateMember } from '@/api/workspaces'
import type { MemberAdd, MemberOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input, Select } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SectionToolbar } from '@/components/ui/SectionToolbar'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Spinner } from '@/components/ui/Spinner'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { toast } from '@/stores/toastStore'

type AssignableRole = MemberAdd['role']

const ASSIGNABLE_ROLES: readonly AssignableRole[] = [
  'WORKSPACE_OWNER',
  'REDTEAM_OPERATOR',
  'SECURITY_AUDITOR',
]

const ROLE_LABEL: Record<string, string> = {
  WORKSPACE_OWNER: '所有者',
  REDTEAM_OPERATOR: '红队操作员',
  SECURITY_AUDITOR: '安全审计员',
}

export function MembersSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canManage = can('workspace:manage_members')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<AssignableRole>('REDTEAM_OPERATOR')
  const [drawerError, setDrawerError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [pageError, setPageError] = useState<string | null>(null)
  const [busyUserId, setBusyUserId] = useState<string | null>(null)

  const membersQuery = useQuery({
    queryKey: ['members', workspaceId],
    queryFn: () => listMembers(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['members', workspaceId] })
  }

  const openDrawer = (): void => {
    setEmail('')
    setRole('REDTEAM_OPERATOR')
    setDrawerError(null)
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    setDrawerError(null)
  }

  const onAdd = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    setDrawerError(null)
    if (!email.trim()) {
      setDrawerError('请输入成员邮箱')
      return
    }
    setPending(true)
    try {
      await addMember(workspaceId, { email: email.trim(), role })
      await refresh()
      toast.success('成员已添加')
      closeDrawer()
    } catch (err) {
      setDrawerError(errorMessage(err, '添加成员失败'))
    } finally {
      setPending(false)
    }
  }

  const onChangeRole = async (member: MemberOut, nextRole: AssignableRole): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setBusyUserId(member.user_id)
    setPageError(null)
    try {
      await updateMember(workspaceId, member.user_id, { role: nextRole })
      await refresh()
      toast.success(`已将 ${member.display_name} 的角色调整为 ${ROLE_LABEL[nextRole]}`)
    } catch (err) {
      setPageError(errorMessage(err, '修改角色失败'))
    } finally {
      setBusyUserId(null)
    }
  }

  const onRemove = async (member: MemberOut): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setBusyUserId(member.user_id)
    setPageError(null)
    try {
      await removeMember(workspaceId, member.user_id)
      await refresh()
      toast.success(`已移除成员 ${member.display_name}`)
    } catch (err) {
      setPageError(errorMessage(err, '移除成员失败'))
    } finally {
      setBusyUserId(null)
    }
  }

  const members = membersQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <SectionToolbar
        title="成员"
        description="管理可访问当前工作空间的成员及其角色权限；非成员无法查看工作空间内的任何数据。"
        action={
          canManage ? (
            <Button
              variant="primary"
              icon={<Plus className="size-3.5" aria-hidden="true" />}
              onClick={openDrawer}
            >
              添加成员
            </Button>
          ) : undefined
        }
      />

      {pageError ? <Notice tone="danger">{pageError}</Notice> : null}
      {!canManage ? (
        <Notice tone="warn">当前角色没有成员管理权限，仅可查看成员列表。</Notice>
      ) : null}

      {membersQuery.isPending ? <Spinner label="正在加载成员…" /> : null}
      {membersQuery.isError ? (
        <Notice tone="danger">成员列表加载失败：{errorMessage(membersQuery.error)}</Notice>
      ) : null}
      {membersQuery.isSuccess && members.length === 0 ? (
        <EmptyState
          title="还没有成员"
          description="点击右上角「添加成员」，通过邮箱邀请成员并分配工作空间角色。"
        />
      ) : null}

      {members.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-line bg-panel">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-line text-[11px] tracking-wide text-ink-subtle">
                  <th className="px-4 py-2.5 font-medium">成员</th>
                  <th className="px-3 py-2.5 font-medium">角色</th>
                  <th className="px-3 py-2.5 font-medium">加入时间</th>
                  <th className="px-4 py-2.5 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {members.map((member) => (
                  <tr key={member.user_id}>
                    <td className="px-4 py-2.5">
                      <span className="block font-medium text-ink">{member.display_name}</span>
                      <span className="block font-mono text-[11px] text-ink-subtle">{member.email}</span>
                    </td>
                    <td className="px-3 py-2.5">
                      {canManage ? (
                        <Select
                          aria-label={`修改 ${member.email} 的角色`}
                          value={member.role}
                          disabled={busyUserId === member.user_id}
                          onChange={(event) =>
                            void onChangeRole(member, event.target.value as AssignableRole)
                          }
                          className="h-7 w-44 text-[11px]"
                        >
                          {ASSIGNABLE_ROLES.map((item) => (
                            <option key={item} value={item}>
                              {ROLE_LABEL[item]}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        <Badge tone="neutral">
                          {ROLE_LABEL[member.role] ?? member.role}
                        </Badge>
                      )}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-ink-subtle">
                      {formatDateTime(member.created_at)}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      {canManage ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          loading={busyUserId === member.user_id}
                          icon={<Trash className="size-3" aria-hidden="true" />}
                          onClick={() => void onRemove(member)}
                        >
                          移除
                        </Button>
                      ) : (
                        <span className="text-[11px] text-ink-subtle">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      <SlideDrawer
        open={drawerOpen}
        title="添加成员"
        description="输入已注册用户的邮箱并分配角色，成员将立即获得对应工作空间的访问权限。"
        onClose={closeDrawer}
        footer={
          <>
            <Button onClick={closeDrawer}>取消</Button>
            <Button
              variant="primary"
              type="submit"
              form="member-form"
              loading={pending}
              icon={<UserPlus className="size-3.5" aria-hidden="true" />}
            >
              添加成员
            </Button>
          </>
        }
      >
        <form id="member-form" onSubmit={onAdd} className="flex flex-col gap-4" noValidate>
          <Field label="成员邮箱" htmlFor="member-email" hint="对方需先在本站注册账号">
            <Input
              id="member-email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="analyst@example.com"
              autoFocus
            />
          </Field>
          <Field label="工作空间角色" htmlFor="member-role">
            <Select
              id="member-role"
              value={role}
              onChange={(event) => setRole(event.target.value as AssignableRole)}
            >
              {ASSIGNABLE_ROLES.map((item) => (
                <option key={item} value={item}>
                  {ROLE_LABEL[item]}
                </option>
              ))}
            </Select>
          </Field>
          {drawerError ? <Notice tone="danger">{drawerError}</Notice> : null}
        </form>
      </SlideDrawer>
    </div>
  )
}
