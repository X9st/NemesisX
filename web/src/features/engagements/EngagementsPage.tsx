import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Swords } from 'lucide-react'

import {
  controlEngagement,
  deleteEngagement,
  downloadEngagementArchive,
  listEngagements,
  updateEngagement,
} from '@/api/engagements'
import type { EngagementDeleteOptions, EngagementOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { cn } from '@/components/ui/cn'
import { CreateEngagementDialog } from '@/features/engagements/CreateEngagementDialog'
import { DeleteEngagementDialog } from '@/features/engagements/DeleteEngagementDialog'
import { EditEngagementDrawer } from '@/features/engagements/EditEngagementDrawer'
import { EngagementsTable } from '@/features/engagements/EngagementsTable'
import { EngagementsToolbar } from '@/features/engagements/EngagementsToolbar'
import { RestoreArchiveDialog } from '@/features/engagements/RestoreArchiveDialog'
import {
  PAGE_SIZE,
  PAGE_SIZE_OPTIONS,
  filterEngagements,
  isBlockedFromDelete,
  readSearchFlag,
  sortEngagements,
  type SortKey,
  type SortState,
  type ToggleSpec,
} from '@/features/engagements/engagementListUtils'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

type TaskScope = 'active' | 'archived'

export function EngagementsPage() {
  const workspaceId = useWorkspaceId()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const rawSearch = useSearch({ strict: false }) as unknown as Record<string, unknown>
  const canManage = can('engagement:create_and_run')
  const canExport = can('evidence:export_raw')

  const [scope, setScope] = useState<TaskScope>('active')
  const [createOpen, setCreateOpen] = useState(false)
  const [restoreOpen, setRestoreOpen] = useState(false)
  const [exportingId, setExportingId] = useState<string | null>(null)
  const [controllingId, setControllingId] = useState<string | null>(null)
  const [archivingId, setArchivingId] = useState<string | null>(null)
  const [editTarget, setEditTarget] = useState<EngagementOut | null>(null)
  const [deleteTargets, setDeleteTargets] = useState<EngagementOut[]>([])
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [modeFilter, setModeFilter] = useState('')
  const [sort, setSort] = useState<SortState | null>(null)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(PAGE_SIZE)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())

  useEffect(() => {
    if (readSearchFlag(rawSearch.new)) {
      setCreateOpen(true)
    }
    if (readSearchFlag(rawSearch.restore)) {
      setRestoreOpen(true)
    }
  }, [rawSearch.new, rawSearch.restore])

  const clearSearch = (): void => {
    void navigate({ to: '/engagements', search: {}, replace: true })
  }

  const engagementsQuery = useQuery({
    queryKey: ['engagements', workspaceId],
    queryFn: () => listEngagements(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const engagements = useMemo(() => engagementsQuery.data ?? [], [engagementsQuery.data])
  const scoped = useMemo(
    () =>
      engagements.filter((item) =>
        scope === 'archived' ? item.status === 'ARCHIVED' : item.status !== 'ARCHIVED',
      ),
    [engagements, scope],
  )
  const filtered = useMemo(
    () => filterEngagements(scoped, { search, statusFilter, modeFilter }),
    [scoped, search, statusFilter, modeFilter],
  )
  const sorted = useMemo(() => sortEngagements(filtered, sort), [filtered, sort])

  useEffect(() => {
    setSelectedIds((current) => {
      if (current.size === 0) {
        return current
      }
      const validIds = new Set(
        engagements
          .filter((item) => current.has(item.id) && !isBlockedFromDelete(item.status))
          .map((item) => item.id),
      )
      return validIds.size === current.size ? current : validIds
    })
  }, [engagements])

  const total = sorted.length
  const totalPages = Math.max(1, Math.ceil(total / pageSize))
  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages)
    }
  }, [page, totalPages])
  const safePage = Math.min(page, totalPages)
  const pageItems = sorted.slice((safePage - 1) * pageSize, safePage * pageSize)

  const switchScope = (next: TaskScope): void => {
    if (next === scope) {
      return
    }
    setScope(next)
    setStatusFilter('')
    setPage(1)
    setSelectedIds(new Set())
  }

  const toggleSelect = (engagement: EngagementOut): void => {
    if (isBlockedFromDelete(engagement.status)) {
      return
    }
    setSelectedIds((current) => {
      const next = new Set(current)
      if (next.has(engagement.id)) {
        next.delete(engagement.id)
      } else {
        next.add(engagement.id)
      }
      return next
    })
  }

  const toggleSelectAll = (items: readonly EngagementOut[]): void => {
    setSelectedIds((current) => {
      const next = new Set(current)
      const allSelected = items.length > 0 && items.every((item) => current.has(item.id))
      for (const item of items) {
        if (allSelected) {
          next.delete(item.id)
        } else {
          next.add(item.id)
        }
      }
      return next
    })
  }

  const onSort = (key: SortKey): void => {
    setPage(1)
    setSort((current) => {
      if (current?.key === key) {
        return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
      }
      return { key, direction: key === 'created_at' ? 'desc' : 'asc' }
    })
  }

  const onPageSizeChange = (nextSize: number): void => {
    setPageSize(nextSize)
    setPage(1)
  }

  const onExport = async (engagement: EngagementOut): Promise<void> => {
    setExportingId(engagement.id)
    try {
      await downloadEngagementArchive(engagement.id, `${engagement.name || engagement.id}.nmx`)
      toast.success('任务包导出已开始下载')
    } catch (err) {
      toast.error(errorMessage(err, '导出任务包失败'))
    } finally {
      setExportingId(null)
    }
  }

  const onControl = async (
    engagement: EngagementOut,
    action: ToggleSpec['action'],
  ): Promise<void> => {
    setControllingId(engagement.id)
    try {
      await controlEngagement(engagement.id, action)
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      toast.success(
        action === 'pause'
          ? `已暂停任务「${engagement.name}」`
          : `已启动任务「${engagement.name}」`,
      )
    } catch (err) {
      toast.error(errorMessage(err, '更新任务状态失败'))
    } finally {
      setControllingId(null)
    }
  }

  const onArchive = async (
    engagement: EngagementOut,
    action: 'archive' | 'unarchive',
  ): Promise<void> => {
    setArchivingId(engagement.id)
    try {
      await controlEngagement(engagement.id, action)
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      setSelectedIds((current) => {
        if (!current.has(engagement.id)) {
          return current
        }
        const next = new Set(current)
        next.delete(engagement.id)
        return next
      })
      toast.success(
        action === 'archive'
          ? `已归档任务「${engagement.name}」`
          : `已取消归档任务「${engagement.name}」`,
      )
    } catch (err) {
      toast.error(errorMessage(err, action === 'archive' ? '归档任务失败' : '取消归档失败'))
    } finally {
      setArchivingId(null)
    }
  }

  const onRename = async (
    engagement: EngagementOut,
    name: string,
  ): Promise<boolean> => {
    try {
      const updated = await updateEngagement(engagement.id, { name })
      queryClient.setQueryData<EngagementOut[]>(
        ['engagements', workspaceId],
        (current) =>
          current?.map((item) =>
            item.id === engagement.id
              ? { ...item, name: updated?.name ?? name }
              : item,
          ) ?? current,
      )
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      toast.success(`已重命名为「${name}」`)
      return true
    } catch (err) {
      toast.error(errorMessage(err, '重命名任务失败'))
      return false
    }
  }

  const requestDelete = (engagement: EngagementOut): void => {
    if (isBlockedFromDelete(engagement.status)) {
      toast.error('任务正在运行或处于活动状态，请先停止或取消任务后再删除')
      return
    }
    setDeleteError(null)
    setDeleteTargets([engagement])
  }

  const onBulkArchive = async (): Promise<void> => {
    const action = scope === 'archived' ? 'unarchive' : 'archive'
    const targets = engagements.filter((item) =>
      selectedIds.has(item.id) &&
      (action === 'archive' ? !isBlockedFromDelete(item.status) : item.status === 'ARCHIVED'),
    )
    if (targets.length === 0) {
      return
    }
    try {
      for (const target of targets) {
        await controlEngagement(target.id, action)
      }
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      setSelectedIds(new Set())
      toast.success(
        action === 'archive'
          ? `已归档 ${targets.length} 个任务`
          : `已取消归档 ${targets.length} 个任务`,
      )
    } catch (err) {
      toast.error(errorMessage(err, action === 'archive' ? '批量归档失败' : '批量取消归档失败'))
    }
  }

  const requestBulkDelete = (): void => {
    const targets = engagements.filter(
      (item) => selectedIds.has(item.id) && !isBlockedFromDelete(item.status),
    )
    if (targets.length === 0) {
      toast.info('请先选择可删除的任务')
      return
    }
    setDeleteError(null)
    setDeleteTargets(targets)
  }

  const closeDelete = (): void => {
    if (!deleting) {
      setDeleteError(null)
      setDeleteTargets([])
    }
  }

  const onConfirmDelete = async (options: EngagementDeleteOptions): Promise<void> => {
    if (deleteTargets.length === 0) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      for (const target of deleteTargets) {
        await deleteEngagement(target.id, options)
      }
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['assets', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['findings', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['playbooks', workspaceId] })
      const deletedIds = new Set(deleteTargets.map((target) => target.id))
      setSelectedIds((current) => new Set([...current].filter((id) => !deletedIds.has(id))))
      toast.success(
        deleteTargets.length === 1
          ? `已删除渗透任务「${deleteTargets[0].name}」`
          : `已删除 ${deleteTargets.length} 个渗透任务`,
      )
      setDeleteTargets([])
    } catch (err) {
      setDeleteError(errorMessage(err, '删除渗透任务失败'))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="workbench-light h-full overflow-y-auto bg-[#F8F9FA] text-slate-900">
      <div className="flex w-full flex-col gap-4 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div
            role="group"
            aria-label="任务视图切换"
            className="inline-flex items-center gap-0.5 rounded-lg bg-slate-200/60 p-0.5"
          >
            <button
              type="button"
              aria-pressed={scope === 'active'}
              onClick={() => switchScope('active')}
              className={cn(
                'inline-flex h-7 items-center rounded-md px-3 text-[13px] font-medium transition-colors duration-150',
                scope === 'active'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900',
              )}
            >
              当前任务
            </button>
            <button
              type="button"
              aria-pressed={scope === 'archived'}
              onClick={() => switchScope('archived')}
              className={cn(
                'inline-flex h-7 items-center rounded-md px-3 text-[13px] font-medium transition-colors duration-150',
                scope === 'archived'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900',
              )}
            >
              已归档
            </button>
          </div>
        </div>

        {!workspaceId ? (
          <Notice tone="warn">
            尚未选择工作空间，请先前往{' '}
            <Link to="/settings" className="underline">
              设置 → 工作区
            </Link>{' '}
            创建工作空间。
          </Notice>
        ) : null}

        {engagementsQuery.isError ? (
          <Notice tone="danger">
            渗透任务列表加载失败：{errorMessage(engagementsQuery.error)}
          </Notice>
        ) : null}

        {workspaceId ? (
          <div className="overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-sm">
            <EngagementsToolbar
              search={search}
              statusFilter={statusFilter}
              modeFilter={modeFilter}
              total={total}
              canManage={canManage}
              selectedCount={selectedIds.size}
              bulkArchiveLabel={
                scope === 'archived'
                  ? `批量取消归档（${selectedIds.size}）`
                  : `批量归档（${selectedIds.size}）`
              }
              onSearchChange={(value) => {
                setSearch(value)
                setPage(1)
              }}
              onStatusChange={(value) => {
                setStatusFilter(value)
                setPage(1)
              }}
              onModeChange={(value) => {
                setModeFilter(value)
                setPage(1)
              }}
              onImport={() => setRestoreOpen(true)}
              onCreate={() => setCreateOpen(true)}
              onBulkDelete={requestBulkDelete}
              onBulkArchive={() => void onBulkArchive()}
            />

            {engagementsQuery.isPending ? (
              <div className="flex min-h-56 items-center justify-center p-6">
                <CenteredSpinner label="正在加载渗透任务…" />
              </div>
            ) : engagementsQuery.isSuccess && engagements.length === 0 ? (
              <div className="p-6">
                <EmptyState
                  icon={<Swords className="size-4" aria-hidden="true" />}
                  title="还没有渗透任务"
                  description="新建渗透任务并选择「仅信息收集」或「允许漏洞验证」模式，随后进入安全工作台观察 AI 的每一步推理与工具调用。"
                  action={
                    canManage ? (
                      <Button
                        variant="dark"
                        size="sm"
                        icon={<Plus className="size-3.5" aria-hidden="true" />}
                        onClick={() => setCreateOpen(true)}
                      >
                        新建渗透任务
                      </Button>
                    ) : undefined
                  }
                />
              </div>
            ) : engagements.length > 0 ? (
              <EngagementsTable
                items={pageItems}
                total={total}
                page={safePage}
                pageSize={pageSize}
                pageSizeOptions={PAGE_SIZE_OPTIONS}
                sort={sort}
                canManage={canManage}
                canExport={canExport}
                selectedIds={selectedIds}
                controllingId={controllingId}
                exportingId={exportingId}
                archivingId={archivingId}
                onSort={onSort}
                onArchive={(engagement, action) => void onArchive(engagement, action)}
                onPageChange={setPage}
                onPageSizeChange={onPageSizeChange}
                onToggleSelect={toggleSelect}
                onToggleSelectAll={toggleSelectAll}
                onControl={(engagement, action) => void onControl(engagement, action)}
                onEdit={setEditTarget}
                onRename={onRename}
                onRequestDelete={requestDelete}
                onExport={(engagement) => void onExport(engagement)}
              />
            ) : null}
          </div>
        ) : null}
      </div>

      {workspaceId ? (
        <>
          <CreateEngagementDialog
            open={createOpen}
            workspaceId={workspaceId}
            surfaceClassName="workbench-light"
            onClose={() => {
              setCreateOpen(false)
              clearSearch()
            }}
            onCreated={() => {
              void queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
            }}
          />
          <RestoreArchiveDialog
            open={restoreOpen}
            workspaceId={workspaceId}
            surfaceClassName="workbench-light"
            onClose={() => {
              setRestoreOpen(false)
              clearSearch()
            }}
          />
          <EditEngagementDrawer
            open={Boolean(editTarget)}
            workspaceId={workspaceId}
            engagement={editTarget}
            surfaceClassName="workbench-light"
            onClose={() => setEditTarget(null)}
          />
          <DeleteEngagementDialog
            open={deleteTargets.length > 0}
            engagements={deleteTargets}
            loading={deleting}
            error={deleteError}
            onConfirm={(options) => void onConfirmDelete(options)}
            onClose={closeDelete}
          />
        </>
      ) : null}
    </div>
  )
}
