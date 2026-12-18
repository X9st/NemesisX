import { useEffect, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Plus, Save } from 'lucide-react'

import { createWorkspace, updateWorkspace } from '@/api/workspaces'
import type { WorkspaceOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input } from '@/components/ui/Field'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { Notice } from '@/components/ui/Notice'
import { usePermissions } from '@/hooks/usePermissions'
import { useCurrentWorkspace } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { useAuthStore } from '@/stores/authStore'
import { toast } from '@/stores/toastStore'

export function WorkspaceSection() {
  const workspace = useCurrentWorkspace()
  const workspaces = useAuthStore((state) => state.workspaces)
  const setWorkspaces = useAuthStore((state) => state.setWorkspaces)
  const setWorkspace = useAuthStore((state) => state.setWorkspace)
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canUpdate = can('workspace:update')

  const [name, setName] = useState(workspace?.name ?? '')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [newName, setNewName] = useState('')
  const [newSlug, setNewSlug] = useState('')
  const [createError, setCreateError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

  useEffect(() => {
    setName(workspace?.name ?? '')
  }, [workspace?.id, workspace?.name])

  const applyWorkspaces = (next: WorkspaceOut[], focusId?: string): void => {
    setWorkspaces(next)
    if (focusId) {
      setWorkspace(focusId)
    }
    void queryClient.invalidateQueries({ queryKey: ['workspaces'] })
  }

  const onSave = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspace) {
      return
    }
    if (!name.trim()) {
      setError('工作空间名称不能为空')
      return
    }
    setSaving(true)
    setError(null)
    try {
      const updated = await updateWorkspace(workspace.id, { name: name.trim() })
      const next = workspaces.map((item) => (item.id === updated.id ? { ...item, ...updated, role: item.role } : item))
      applyWorkspaces(next)
      toast.success('工作空间名称已更新')
    } catch (err) {
      setError(errorMessage(err, '更新工作空间失败'))
    } finally {
      setSaving(false)
    }
  }

  const onCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!newName.trim()) {
      setCreateError('请输入工作空间名称')
      return
    }
    setCreating(true)
    setCreateError(null)
    try {
      const created = await createWorkspace({
        name: newName.trim(),
        slug: newSlug.trim() ? newSlug.trim() : undefined,
      })
      applyWorkspaces([...useAuthStore.getState().workspaces, created], created.id)
      setNewName('')
      setNewSlug('')
      toast.success(`工作空间「${created.name}」已创建并切换`)
    } catch (err) {
      setCreateError(errorMessage(err, '创建工作空间失败'))
    } finally {
      setCreating(false)
    }
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <section className="rounded-lg border border-line bg-panel p-4">
        <h3 className="text-sm font-semibold text-ink">当前工作空间</h3>
        {workspace ? (
          <>
            <form onSubmit={onSave} className="mt-3 flex flex-col gap-3" noValidate>
              <Field label="工作空间名称" htmlFor="workspace-name">
                <Input
                  id="workspace-name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  disabled={!canUpdate}
                />
              </Field>
              {error ? <Notice tone="danger">{error}</Notice> : null}
              <div className="flex items-center gap-2">
                <Button
                  type="submit"
                  variant="primary"
                  loading={saving}
                  disabled={!canUpdate || name.trim() === workspace.name}
                  title={canUpdate ? undefined : '需要 workspace:update 权限'}
                  icon={<Save className="size-3.5" aria-hidden="true" />}
                >
                  保存名称
                </Button>
                {!canUpdate ? (
                  <span className="text-[11px] text-ink-subtle">
                    当前角色没有 <span className="font-mono">workspace:update</span> 权限
                  </span>
                ) : null}
              </div>
            </form>

            <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-[11px]">
              <div>
                <dt className="text-ink-subtle">Slug</dt>
                <dd className="font-mono text-ink-muted">{workspace.slug}</dd>
              </div>
              <div>
                <dt className="text-ink-subtle">工作空间 ID</dt>
                <dd className="font-mono break-all text-ink-muted">{workspace.id}</dd>
              </div>
              <div>
                <dt className="text-ink-subtle">创建时间</dt>
                <dd className="font-mono text-ink-muted">{formatDateTime(workspace.created_at)}</dd>
              </div>
              <div>
                <dt className="text-ink-subtle">角色</dt>
                <dd className="font-mono text-ink-muted">{workspace.role ?? '—'}</dd>
              </div>
            </dl>

            <div className="mt-4">
              <p className="mb-1.5 text-[11px] text-ink-subtle">配额配置（quota_config）</p>
              <JsonBlock value={workspace.quota_config} maxHeightClass="max-h-40" />
            </div>
          </>
        ) : (
          <p className="mt-2 text-xs text-ink-muted">
            尚未选择工作空间。请在右侧创建一个新的工作空间。
          </p>
        )}
      </section>

      <section className="rounded-lg border border-line bg-panel p-4">
        <h3 className="text-sm font-semibold text-ink">新建工作空间</h3>
        <p className="mt-1 text-xs text-ink-muted">创建者自动成为工作空间所有者（WORKSPACE_OWNER）。</p>
        <form onSubmit={onCreate} className="mt-3 flex flex-col gap-3" noValidate>
          <Field label="名称" htmlFor="new-workspace-name">
            <Input
              id="new-workspace-name"
              value={newName}
              onChange={(event) => setNewName(event.target.value)}
              placeholder="例如：红队演练"
            />
          </Field>
          <Field label="Slug（可选）" htmlFor="new-workspace-slug" hint="小写字母、数字与连字符，2–63 位">
            <Input
              id="new-workspace-slug"
              value={newSlug}
              onChange={(event) => setNewSlug(event.target.value)}
              placeholder="redteam-drill"
              className="font-mono"
            />
          </Field>
          {createError ? <Notice tone="danger">{createError}</Notice> : null}
          <Button
            type="submit"
            loading={creating}
            icon={<Plus className="size-3.5" aria-hidden="true" />}
            className="self-start"
          >
            创建工作空间
          </Button>
        </form>
      </section>
    </div>
  )
}
