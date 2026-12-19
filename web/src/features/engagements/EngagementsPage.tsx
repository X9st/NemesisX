import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Swords } from 'lucide-react'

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
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { CreateEngagementDialog } from '@/features/engagements/CreateEngagementDialog'
import { DeleteEngagementDialog } from '@/features/engagements/DeleteEngagementDialog'
import { EditEngagementDrawer } from '@/features/engagements/EditEngagementDrawer'
import { EngagementsTable } from '@/features/engagements/EngagementsTable'
import { EngagementsToolbar } from '@/features/engagements/EngagementsToolbar'
import { RestoreArchiveDialog } from '@/features/engagements/RestoreArchiveDialog'
import {
  PAGE_SIZE,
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

export function EngagementsPage() {
  const workspaceId = useWorkspaceId()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const rawSearch = useSearch({ strict: false }) as unknown as Record<string, unknown>
  const canManage = can('engagement:create_and_run')
  const canExport = can('evidence:export_raw')

  const [createOpen, setCreateOpen] = useState(false)
  const [restoreOpen, setRestoreOpen] = useState(false)
  const [exportingId, setExportingId] = useState<string | null>(null)
  const [controllingId, setControllingId] = useState<string | null>(null)
  const [editTarget, setEditTarget] = useState<EngagementOut | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<EngagementOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [modeFilter, setModeFilter] = useState('')
  const [sort, setSort] = useState<SortState | null>(null)
  const [page, setPage] = useState(1)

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
  const filtered = useMemo(
    () => filterEngagements(engagements, { search, statusFilter, modeFilter }),
    [engagements, search, statusFilter, modeFilter],
  )
  const sorted = useMemo(() => sortEngagements(filtered, sort), [filtered, sort])

  const total = sorted.length
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages)
    }
  }, [page, totalPages])
  const safePage = Math.min(page, totalPages)
  const pageItems = sorted.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE)

  const onSort = (key: SortKey): void => {
    setPage(1)
    setSort((current) => {
      if (current?.key === key) {
        return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
      }
      return { key, direction: key === 'created_at' ? 'desc' : 'asc' }
    })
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
    setDeleteTarget(engagement)
  }

  const closeDelete = (): void => {
    if (!deleting) {
      setDeleteError(null)
      setDeleteTarget(null)
    }
  }

  const onConfirmDelete = async (options: EngagementDeleteOptions): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteEngagement(deleteTarget.id, options)
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['assets', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['findings', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['playbooks', workspaceId] })
      toast.success(`已删除渗透任务「${deleteTarget.name}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除渗透任务失败'))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-5 px-6 py-8 lg:px-10">
        <PageHeader
          title="渗透任务"
          description="每个渗透任务对应一次可回溯、可分叉的授权测试，进入工作台即可查看实时攻击路径与每一步推理。"
        />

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
          <EngagementsToolbar
            search={search}
            statusFilter={statusFilter}
            modeFilter={modeFilter}
            total={total}
            canManage={canManage}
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
          />
        ) : null}

        {workspaceId && engagementsQuery.isPending ? (
          <CenteredSpinner label="正在加载渗透任务…" />
        ) : null}

        {engagementsQuery.isSuccess && engagements.length === 0 ? (
          <EmptyState
            icon={<Swords className="size-4" aria-hidden="true" />}
            title="还没有渗透任务"
            description="新建渗透任务并选择「仅信息收集」或「允许漏洞验证」模式，随后进入安全工作台观察 AI 的每一步推理与工具调用。"
            action={
              canManage ? (
                <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
                  新建渗透任务
                </Button>
              ) : undefined
            }
          />
        ) : null}

        {engagements.length > 0 ? (
          <EngagementsTable
            items={pageItems}
            total={total}
            page={safePage}
            sort={sort}
            canManage={canManage}
            canExport={canExport}
            controllingId={controllingId}
            exportingId={exportingId}
            onSort={onSort}
            onPageChange={setPage}
            onControl={(engagement, action) => void onControl(engagement, action)}
            onEdit={setEditTarget}
            onRename={onRename}
            onRequestDelete={requestDelete}
            onExport={(engagement) => void onExport(engagement)}
          />
        ) : null}
      </div>

      {workspaceId ? (
        <>
          <CreateEngagementDialog
            open={createOpen}
            workspaceId={workspaceId}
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
            onClose={() => {
              setRestoreOpen(false)
              clearSearch()
            }}
          />
          <EditEngagementDrawer
            open={Boolean(editTarget)}
            workspaceId={workspaceId}
            engagement={editTarget}
            onClose={() => setEditTarget(null)}
          />
          <DeleteEngagementDialog
            open={Boolean(deleteTarget)}
            engagement={deleteTarget}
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
