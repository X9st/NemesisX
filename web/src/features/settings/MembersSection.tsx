import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2, UserPlus } from 'lucide-react'

import { addMember, listMembers, removeMember, updateMember } from '@/api/workspaces'
import type { MemberAdd, MemberOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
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

  const [editTarget, setEditTarget] = useState<MemberOut | null>(null)
  const [editRole, setEditRole] = useState<AssignableRole>('REDTEAM_OPERATOR')
  const [editError, setEditError] = useState<string | null>(null)
  const [savingEdit, setSavingEdit] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<MemberOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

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

  const openEditRole = (member: MemberOut): void => {
    setEditRole(member.role)
    setEditError(null)
    setEditTarget(member)
  }

  const closeEditRole = (): void => {
    if (!savingEdit) {
      setEditTarget(null)
      setEditError(null)
    }
  }

  const onSaveRole = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId || !editTarget) {
      return
    }
    setSavingEdit(true)
    setEditError(null)
    try {
      await updateMember(workspaceId, editTarget.user_id, { role: editRole })
      await refresh()
      toast.success(`已将 ${editTarget.display_name} 的角色调整为 ${ROLE_LABEL[editRole]}`)
      setEditTarget(null)
    } catch (err) {
      setEditError(errorMessage(err, '修改角色失败'))
    } finally {
      setSavingEdit(false)
    }
  }

  const onConfirmRemove = async (): Promise<void> => {
    if (!workspaceId || !deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await removeMember(workspaceId, deleteTarget.user_id)
      await refresh()
      toast.success(`已移除成员 ${deleteTarget.display_name}`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '移除成员失败'))
    } finally {
      setDeleting(false)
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
        <div className="overflow-hidden rounded-xl border border-slate-200/80 bg-white">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[620px] border-collapse text-left text-[13px] font-normal">
              <thead>
                <tr className="border-b border-slate-200/70 text-[12px] font-medium tracking-wide text-slate-600">
                  <th className="px-4 py-2.5 font-medium">成员</th>
                  <th className="w-[128px] px-3 py-2.5 font-medium whitespace-nowrap">角色</th>
                  <th className="w-[172px] px-3 py-2.5 font-medium whitespace-nowrap">加入时间</th>
                  <th className="w-[176px] px-4 py-2.5 text-right font-medium whitespace-nowrap">
                    操作
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200/70">
                {members.map((member) => (
                  <tr key={member.user_id}>
                    <td className="min-w-0 px-4 py-2.5">
                      <span className="block truncate text-[13px] font-medium text-slate-900">
                        {member.display_name}
                      </span>
                      <span className="block truncate text-[12px] text-slate-600">
                        {member.email}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <Badge tone="neutral">
                        {ROLE_LABEL[member.role] ?? member.role}
                      </Badge>
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-[13px] text-slate-600 tabular-nums">
                      {formatDateTime(member.created_at)}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      {canManage ? (
                        <div className="flex items-center justify-end gap-1">
                          <Button
                            size="sm"
                            variant="ghost"
                            icon={<Pencil className="size-3" aria-hidden="true" />}
                            onClick={() => openEditRole(member)}
                            aria-label={`编辑成员 ${member.display_name}`}
                          >
                            编辑角色
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            icon={<Trash2 className="size-3" aria-hidden="true" />}
                            onClick={() => {
                              setDeleteError(null)
                              setDeleteTarget(member)
                            }}
                            aria-label={`移除成员 ${member.display_name}`}
                          >
                            移除
                          </Button>
                        </div>
                      ) : (
                        <span className="text-[13px] text-slate-600">—</span>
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

      <SlideDrawer
        open={Boolean(editTarget)}
        title="编辑成员角色"
        description="修改成员在当前工作空间的角色；系统会阻止降级最后一名所有者。"
        onClose={closeEditRole}
        footer={
          <>
            <Button onClick={closeEditRole} disabled={savingEdit}>
              取消
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="member-role-form"
              loading={savingEdit}
            >
              保存更改
            </Button>
          </>
        }
      >
        <form id="member-role-form" onSubmit={onSaveRole} className="flex flex-col gap-4" noValidate>
          <div className="rounded-lg bg-slate-50 px-3 py-2.5">
            <p className="text-xs font-medium text-slate-900">{editTarget?.display_name}</p>
            <p className="mt-0.5 font-mono text-[13px] text-slate-600">{editTarget?.email}</p>
          </div>
          <Field label="工作空间角色" htmlFor="member-edit-role">
            <Select
              id="member-edit-role"
              value={editRole}
              onChange={(event) => setEditRole(event.target.value as AssignableRole)}
            >
              {ASSIGNABLE_ROLES.map((item) => (
                <option key={item} value={item}>
                  {ROLE_LABEL[item]}
                </option>
              ))}
            </Select>
          </Field>
          {editError ? <Notice tone="danger">{editError}</Notice> : null}
        </form>
      </SlideDrawer>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="移除成员"
        description={
          <>
            确定将成员「
            <span className="font-medium text-slate-900">{deleteTarget?.display_name}</span>」
            （{deleteTarget?.email}）移出当前工作空间吗？移除后该成员将无法访问此空间内的任何数据。
          </>
        }
        confirmLabel="确认移除"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void onConfirmRemove()}
        onClose={() => {
          if (!deleting) {
            setDeleteTarget(null)
            setDeleteError(null)
          }
        }}
      />
    </div>
  )
}
