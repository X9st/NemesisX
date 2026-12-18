import { useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus } from 'lucide-react'

import { createWorkspace, updateWorkspace } from '@/api/workspaces'
import type { WorkspaceOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SectionToolbar } from '@/components/ui/SectionToolbar'
import { ShortId } from '@/components/ui/ShortId'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { useCurrentWorkspace } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime, formatNumber } from '@/lib/format'
import { roleLabel } from '@/lib/permissions'
import { useAuthStore } from '@/stores/authStore'
import { toast } from '@/stores/toastStore'

const QUOTA_MAX_CONCURRENT = 'max_concurrent_engagements'
const QUOTA_MONTHLY_TOKENS = 'monthly_token_limit'

function readNumberInput(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? String(value) : ''
}

function readQuotaNumber(quota: Record<string, unknown>, key: string): number | null {
  const value = quota[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function parseOptionalNonNegativeInt(
  text: string,
  label: string,
): { value?: number; error?: string } {
  const trimmed = text.trim()
  if (!trimmed) {
    return {}
  }
  const parsed = Number(trimmed)
  if (!Number.isFinite(parsed) || parsed < 0 || !Number.isInteger(parsed)) {
    return { error: `${label}需为不小于 0 的整数` }
  }
  return { value: parsed }
}

export function WorkspaceSection() {
  const workspace = useCurrentWorkspace()
  const workspaces = useAuthStore((state) => state.workspaces)
  const setWorkspaces = useAuthStore((state) => state.setWorkspaces)
  const setWorkspace = useAuthStore((state) => state.setWorkspace)
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canUpdate = can('workspace:update')

  const [editOpen, setEditOpen] = useState(false)
  const [editName, setEditName] = useState('')
  const [maxConcurrent, setMaxConcurrent] = useState('')
  const [monthlyTokens, setMonthlyTokens] = useState('')
  const [editError, setEditError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const [createOpen, setCreateOpen] = useState(false)
  const [newName, setNewName] = useState('')
  const [newSlug, setNewSlug] = useState('')
  const [createError, setCreateError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

  const applyWorkspaces = (next: WorkspaceOut[], focusId?: string): void => {
    setWorkspaces(next)
    if (focusId) {
      setWorkspace(focusId)
    }
    void queryClient.invalidateQueries({ queryKey: ['workspaces'] })
  }

  const openEdit = (): void => {
    if (!workspace) {
      return
    }
    const quota = workspace.quota_config ?? {}
    setEditName(workspace.name)
    setMaxConcurrent(readNumberInput(quota[QUOTA_MAX_CONCURRENT]))
    setMonthlyTokens(readNumberInput(quota[QUOTA_MONTHLY_TOKENS]))
    setEditError(null)
    setEditOpen(true)
  }

  const closeEdit = (): void => {
    setEditOpen(false)
    setEditError(null)
  }

  const onSaveEdit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspace) {
      return
    }
    setEditError(null)
    if (!editName.trim()) {
      setEditError('工作空间名称不能为空')
      return
    }
    const concurrent = parseOptionalNonNegativeInt(maxConcurrent, '最大并发任务数')
    if (concurrent.error) {
      setEditError(concurrent.error)
      return
    }
    const tokens = parseOptionalNonNegativeInt(monthlyTokens, '月度 Token 上限')
    if (tokens.error) {
      setEditError(tokens.error)
      return
    }
    const nextQuota: Record<string, unknown> = { ...(workspace.quota_config ?? {}) }
    if (concurrent.value === undefined) {
      delete nextQuota[QUOTA_MAX_CONCURRENT]
    } else {
      nextQuota[QUOTA_MAX_CONCURRENT] = concurrent.value
    }
    if (tokens.value === undefined) {
      delete nextQuota[QUOTA_MONTHLY_TOKENS]
    } else {
      nextQuota[QUOTA_MONTHLY_TOKENS] = tokens.value
    }
    setSaving(true)
    try {
      const updated = await updateWorkspace(workspace.id, {
        name: editName.trim(),
        quota_config: nextQuota,
      })
      const next = workspaces.map((item) =>
        item.id === updated.id ? { ...item, ...updated, role: item.role } : item,
      )
      applyWorkspaces(next)
      toast.success('工作空间设置已保存')
      closeEdit()
    } catch (err) {
      setEditError(errorMessage(err, '更新工作空间失败'))
    } finally {
      setSaving(false)
    }
  }

  const openCreate = (): void => {
    setNewName('')
    setNewSlug('')
    setCreateError(null)
    setCreateOpen(true)
  }

  const closeCreate = (): void => {
    setCreateOpen(false)
    setCreateError(null)
  }

  const onCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    setCreateError(null)
    if (!newName.trim()) {
      setCreateError('请输入工作空间名称')
      return
    }
    setCreating(true)
    try {
      const created = await createWorkspace({
        name: newName.trim(),
        slug: newSlug.trim() ? newSlug.trim() : undefined,
      })
      applyWorkspaces([...useAuthStore.getState().workspaces, created], created.id)
      toast.success(`工作空间「${created.name}」已创建并切换`)
      closeCreate()
    } catch (err) {
      setCreateError(errorMessage(err, '创建工作空间失败'))
    } finally {
      setCreating(false)
    }
  }

  const quota = workspace?.quota_config ?? {}
  const maxConcurrentValue = readQuotaNumber(quota, QUOTA_MAX_CONCURRENT)
  const monthlyTokenValue = readQuotaNumber(quota, QUOTA_MONTHLY_TOKENS)

  return (
    <div className="flex flex-col gap-4">
      <SectionToolbar
        title="当前工作空间"
        description="查看工作空间标识、当前角色与资源配额；修改名称或配额请点击「编辑设置」。"
        action={
          <>
            {canUpdate && workspace ? (
              <Button icon={<Pencil className="size-3.5" aria-hidden="true" />} onClick={openEdit}>
                编辑设置
              </Button>
            ) : null}
            <Button
              variant="primary"
              icon={<Plus className="size-3.5" aria-hidden="true" />}
              onClick={openCreate}
            >
              新建工作空间
            </Button>
          </>
        }
      />

      {workspace ? (
        <section className="rounded-lg border border-line bg-panel p-4">
          <dl className="grid grid-cols-1 gap-x-6 gap-y-3 text-xs sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <dt className="text-[11px] text-ink-subtle">工作空间名称</dt>
              <dd className="mt-0.5 text-ink">{workspace.name}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-subtle">标识（Slug）</dt>
              <dd className="mt-0.5 font-mono text-ink-muted">{workspace.slug}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-subtle">当前角色</dt>
              <dd className="mt-0.5 text-ink">{roleLabel(workspace.role)}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-subtle">工作空间 ID</dt>
              <dd className="mt-0.5">
                <ShortId id={workspace.id} label="工作空间 ID" className="text-[11px]" />
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-subtle">创建时间</dt>
              <dd className="mt-0.5 font-mono text-ink-muted">{formatDateTime(workspace.created_at)}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-subtle">最大并发任务数</dt>
              <dd className="mt-0.5 font-mono text-ink-muted">
                {maxConcurrentValue !== null ? formatNumber(maxConcurrentValue) : '未限制'}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-subtle">月度 Token 上限</dt>
              <dd className="mt-0.5 font-mono text-ink-muted">
                {monthlyTokenValue !== null ? formatNumber(monthlyTokenValue) : '未限制'}
              </dd>
            </div>
          </dl>
          {!canUpdate ? (
            <p className="mt-3 text-[11px] text-ink-subtle">
              当前角色没有工作空间管理权限，仅可查看配置。
            </p>
          ) : null}
        </section>
      ) : (
        <EmptyState
          title="尚未选择工作空间"
          description="点击右上角「新建工作空间」创建一个工作空间，随后即可管理成员、凭证与渗透任务。"
        />
      )}

      <SlideDrawer
        open={editOpen}
        title="编辑工作空间"
        description="修改工作空间名称或配额设置；配额留空表示不限制。"
        onClose={closeEdit}
        footer={
          <>
            <Button onClick={closeEdit}>取消</Button>
            <Button variant="primary" type="submit" form="workspace-edit-form" loading={saving}>
              保存设置
            </Button>
          </>
        }
      >
        <form
          id="workspace-edit-form"
          onSubmit={onSaveEdit}
          className="flex flex-col gap-4"
          noValidate
        >
          <Field label="工作空间名称" htmlFor="edit-workspace-name">
            <Input
              id="edit-workspace-name"
              value={editName}
              onChange={(event) => setEditName(event.target.value)}
              autoFocus
            />
          </Field>
          <Field
            label="最大并发任务数"
            htmlFor="edit-max-concurrent"
            hint="同时运行的渗透任务上限，留空表示不限制"
          >
            <Input
              id="edit-max-concurrent"
              type="number"
              min={0}
              step={1}
              value={maxConcurrent}
              onChange={(event) => setMaxConcurrent(event.target.value)}
              placeholder="留空表示不限制"
            />
          </Field>
          <Field
            label="月度 Token 上限"
            htmlFor="edit-monthly-tokens"
            hint="每月模型调用 Token 总量预算，留空表示不限制"
          >
            <Input
              id="edit-monthly-tokens"
              type="number"
              min={0}
              step={1}
              value={monthlyTokens}
              onChange={(event) => setMonthlyTokens(event.target.value)}
              placeholder="例如 5000000"
            />
          </Field>
          {editError ? <Notice tone="danger">{editError}</Notice> : null}
        </form>
      </SlideDrawer>

      <SlideDrawer
        open={createOpen}
        title="新建工作空间"
        description="创建工作空间后你会自动成为所有者，可管理成员、凭证与全部任务。"
        onClose={closeCreate}
        footer={
          <>
            <Button onClick={closeCreate}>取消</Button>
            <Button
              variant="primary"
              type="submit"
              form="workspace-create-form"
              loading={creating}
              icon={<Plus className="size-3.5" aria-hidden="true" />}
            >
              创建工作空间
            </Button>
          </>
        }
      >
        <form
          id="workspace-create-form"
          onSubmit={onCreate}
          className="flex flex-col gap-4"
          noValidate
        >
          <Field label="工作空间名称" htmlFor="new-workspace-name">
            <Input
              id="new-workspace-name"
              value={newName}
              onChange={(event) => setNewName(event.target.value)}
              placeholder="例如：红队演练"
              autoFocus
            />
          </Field>
          <Field
            label="标识（Slug，可选）"
            htmlFor="new-workspace-slug"
            hint="小写字母、数字与连字符，2–63 位；留空自动生成"
          >
            <Input
              id="new-workspace-slug"
              value={newSlug}
              onChange={(event) => setNewSlug(event.target.value)}
              placeholder="redteam-drill"
              className="font-mono"
            />
          </Field>
          {createError ? <Notice tone="danger">{createError}</Notice> : null}
        </form>
      </SlideDrawer>
    </div>
  )
}
