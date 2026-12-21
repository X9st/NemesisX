import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bug } from 'lucide-react'

import { queryAssets } from '@/api/assets'
import { listEngagements } from '@/api/engagements'
import {
  createRetest,
  deleteFinding,
  listFindings,
  updateFindingStatus,
} from '@/api/findings'
import type { AssetOut, EngagementOut, FindingOut } from '@/api/types'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { TablePagination } from '@/components/ui/TablePagination'
import { cn } from '@/components/ui/cn'
import { FindingEditDrawer } from '@/features/findings/FindingEditDrawer'
import { FindingStatsCards } from '@/features/findings/FindingStatsCards'
import { FindingsTable } from '@/features/findings/FindingsTable'
import { FindingsToolbar } from '@/features/findings/FindingsToolbar'
import {
  DEFAULT_FINDING_FILTERS,
  FINDINGS_PAGE_SIZE,
  buildFindingsCsv,
  computeFindingStats,
  filterFindings,
  groupFindingsByAsset,
  groupFindingsByEngagement,
  sortFindings,
  vulnClassOptions,
  type FindingFilterState,
  type FindingStatKind,
  type FindingsSort,
  type FindingsViewMode,
} from '@/features/findings/findingsCenterUtils'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { findingStatusLabel, retestResultLabel } from '@/lib/findingStatus'
import { shortId } from '@/lib/format'
import { triggerBlobDownload } from '@/lib/download'
import { toast } from '@/stores/toastStore'
import type { FindingStatus } from '@/lib/enums'

const VIEW_MODES: readonly { id: FindingsViewMode; label: string }[] = [
  { id: 'all', label: '全部发现' },
  { id: 'engagement', label: '按任务分组' },
  { id: 'asset', label: '按资产' },
]

const SEVERITY_STAT_KEYS: Partial<Record<FindingStatKind, string>> = {
  critical: 'CRITICAL',
  high: 'HIGH',
  medium: 'MEDIUM',
  low: 'LOW',
}

export function FindingsPage() {
  const workspaceId = useWorkspaceId()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canTriage = can('finding:triage_status')
  const canRetest = can('playbook:execute_retest')

  const [viewMode, setViewMode] = useState<FindingsViewMode>('all')
  const [filters, setFilters] = useState<FindingFilterState>(DEFAULT_FINDING_FILTERS)
  const [sort, setSort] = useState<FindingsSort>('severity')
  const [page, setPage] = useState(1)
  const [selectedIds, setSelectedIds] = useState<ReadonlySet<string>>(new Set())
  const [editTarget, setEditTarget] = useState<FindingOut | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<FindingOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [retestingId, setRetestingId] = useState<string | null>(null)

  const findingsQuery = useQuery({
    queryKey: ['findings', workspaceId],
    queryFn: () => listFindings(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })
  const engagementsQuery = useQuery({
    queryKey: ['engagements', workspaceId],
    queryFn: () => listEngagements(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })
  const assetsQuery = useQuery({
    queryKey: ['assets', 'lookup', workspaceId],
    queryFn: () =>
      queryAssets(workspaceId ?? '', { query: 'risk >= 0', limit: 100, offset: 0 }),
    enabled: Boolean(workspaceId),
    staleTime: 30_000,
  })

  const allFindings = useMemo(() => findingsQuery.data ?? [], [findingsQuery.data])
  const engagements = useMemo<EngagementOut[]>(
    () => engagementsQuery.data ?? [],
    [engagementsQuery.data],
  )
  const assets = useMemo<AssetOut[]>(
    () => assetsQuery.data?.items ?? [],
    [assetsQuery.data],
  )
  const engagementMap = useMemo(
    () => new Map(engagements.map((item) => [item.id, item.name])),
    [engagements],
  )
  const assetMap = useMemo(
    () => new Map(assets.map((item) => [item.id, item.identifier])),
    [assets],
  )
  const assetLabel = useCallback(
    (assetId: string): string =>
      assetMap.get(assetId) ?? `资产 ${shortId(assetId, 8)}`,
    [assetMap],
  )
  const engagementName = useCallback(
    (engagementId: string): string =>
      engagementMap.get(engagementId) ?? `任务 ${shortId(engagementId, 8)}`,
    [engagementMap],
  )

  const stats = useMemo(() => computeFindingStats(allFindings), [allFindings])
  const vulnClasses = useMemo(() => vulnClassOptions(allFindings), [allFindings])
  const filtered = useMemo(
    () =>
      filterFindings(allFindings, filters, {
        assetLabel,
        engagementName,
      }),
    [allFindings, filters, assetLabel, engagementName],
  )
  const sorted = useMemo(() => sortFindings(filtered, sort), [filtered, sort])
  const total = sorted.length
  const totalPages = Math.max(1, Math.ceil(total / FINDINGS_PAGE_SIZE))
  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages)
    }
  }, [page, totalPages])
  const safePage = Math.min(page, totalPages)
  const pageItems = sorted.slice(
    (safePage - 1) * FINDINGS_PAGE_SIZE,
    safePage * FINDINGS_PAGE_SIZE,
  )
  const groups = useMemo(() => {
    if (viewMode === 'engagement') {
      return groupFindingsByEngagement(sorted, engagements)
    }
    if (viewMode === 'asset') {
      return groupFindingsByAsset(sorted, assets)
    }
    return []
  }, [viewMode, sorted, engagements, assets])

  useEffect(() => {
    setSelectedIds((current) => {
      if (current.size === 0) {
        return current
      }
      const visible = new Set(sorted.map((item) => item.id))
      const next = new Set<string>()
      for (const id of current) {
        if (visible.has(id)) {
          next.add(id)
        }
      }
      return next.size === current.size ? current : next
    })
  }, [sorted])

  const activeStat = useMemo<FindingStatKind | null>(() => {
    if (!filters.severity && !filters.status) {
      return 'total'
    }
    if (filters.status === 'TRIAGING' && !filters.severity) {
      return 'pending'
    }
    if (!filters.status && filters.severity) {
      const match = Object.entries(SEVERITY_STAT_KEYS).find(
        ([, value]) => value === filters.severity,
      )
      return (match?.[0] as FindingStatKind | undefined) ?? null
    }
    return null
  }, [filters.severity, filters.status])

  const updateFilters = (patch: Partial<FindingFilterState>): void => {
    setFilters((current) => ({ ...current, ...patch }))
    setPage(1)
  }

  const onStatSelect = (kind: FindingStatKind): void => {
    setPage(1)
    if (kind === 'total') {
      setFilters((current) => ({ ...current, severity: '', status: '' }))
      return
    }
    if (kind === 'pending') {
      setFilters((current) => ({
        ...current,
        severity: '',
        status: current.status === 'TRIAGING' && !current.severity ? '' : 'TRIAGING',
      }))
      return
    }
    const severity = SEVERITY_STAT_KEYS[kind]
    if (!severity) {
      return
    }
    setFilters((current) => ({
      ...current,
      status: '',
      severity: current.severity === severity && !current.status ? '' : severity,
    }))
  }

  const openFinding = useCallback(
    (findingId: string): void => {
      void navigate({ to: '/findings/$findingId', params: { findingId } })
    },
    [navigate],
  )

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['findings'] })
    await queryClient.invalidateQueries({ queryKey: ['playbooks'] })
    await queryClient.invalidateQueries({ queryKey: ['overview'] })
  }

  const toggleRow = (findingId: string): void => {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (next.has(findingId)) {
        next.delete(findingId)
      } else {
        next.add(findingId)
      }
      return next
    })
  }

  const toggleAll = (): void => {
    const ids = pageItems.map((item) => item.id)
    setSelectedIds((current) => {
      const allSelected = ids.length > 0 && ids.every((id) => current.has(id))
      if (allSelected) {
        return new Set()
      }
      return new Set(ids)
    })
  }

  const onStatusChange = async (
    finding: FindingOut,
    status: FindingStatus,
  ): Promise<void> => {
    try {
      await updateFindingStatus(finding.id, status)
      await refresh()
      toast.success(`「${finding.title}」已标记为${findingStatusLabel(status)}`)
    } catch (err) {
      toast.error(errorMessage(err, '更新漏洞状态失败'))
    }
  }

  const onRetest = async (finding: FindingOut): Promise<void> => {
    setRetestingId(finding.id)
    try {
      const result = await createRetest(finding.id, { mode: 'auto' })
      await refresh()
      toast.success(`已发起复测：${finding.title}（${retestResultLabel(result.result)}）`)
    } catch (err) {
      toast.error(errorMessage(err, '发起复测失败'))
    } finally {
      setRetestingId(null)
    }
  }

  const onExport = (): void => {
    const csv = buildFindingsCsv(sorted, assetLabel, engagementName)
    triggerBlobDownload(
      new Blob([csv], { type: 'text/csv;charset=utf-8' }),
      `nemesisx-findings-${new Date().toISOString().slice(0, 10)}.csv`,
    )
    toast.success(`已导出 ${sorted.length} 条漏洞`)
  }

  const onConfirmDelete = async (): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteFinding(deleteTarget.id)
      await refresh()
      setSelectedIds((current) => {
        const next = new Set(current)
        next.delete(deleteTarget.id)
        return next
      })
      toast.success(`已删除漏洞「${deleteTarget.title}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除漏洞失败'))
    } finally {
      setDeleting(false)
    }
  }

  const tableProps = {
    selectedIds,
    canTriage,
    canRetest,
    retestingId,
    assetLabel,
    engagementName,
    onToggleRow: toggleRow,
    onToggleAll: toggleAll,
    onOpen: (finding: FindingOut) => openFinding(finding.id),
    onDelete: (finding: FindingOut) => {
      setDeleteError(null)
      setDeleteTarget(finding)
    },
    onRetest: (finding: FindingOut) => void onRetest(finding),
    onStatusChange: (finding: FindingOut, status: FindingStatus) =>
      void onStatusChange(finding, status),
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-4 p-6 lg:p-8">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0">
            <h1 className="text-[18px] leading-tight font-semibold tracking-tight text-slate-900">
              漏洞中心
            </h1>
            <p className="mt-1 text-[12px] text-slate-500">跨任务漏洞汇总</p>
          </div>
          <div
            role="group"
            aria-label="漏洞视图切换"
            className="inline-flex items-center gap-0.5 rounded-lg bg-slate-100 p-0.5"
          >
            {VIEW_MODES.map((mode) => {
              const selected = viewMode === mode.id
              return (
                <button
                  key={mode.id}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => {
                    setViewMode(mode.id)
                    setPage(1)
                  }}
                  className={cn(
                    'inline-flex h-8 items-center rounded-md px-3 text-[13px] font-medium transition-colors duration-150',
                    selected
                      ? 'bg-white text-slate-900 shadow-sm'
                      : 'text-slate-600 hover:text-slate-900',
                  )}
                >
                  {mode.label}
                </button>
              )
            })}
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

        {workspaceId ? (
          <FindingStatsCards stats={stats} active={activeStat} onSelect={onStatSelect} />
        ) : null}

        {findingsQuery.isError ? (
          <Notice tone="danger">
            漏洞列表加载失败：{errorMessage(findingsQuery.error)}
          </Notice>
        ) : null}

        {workspaceId && findingsQuery.isPending ? (
          <CenteredSpinner label="正在加载漏洞…" />
        ) : null}

        {workspaceId && findingsQuery.isSuccess && allFindings.length === 0 ? (
          <EmptyState
            icon={<Bug className="size-4" aria-hidden="true" />}
            title="还没有发现漏洞"
            description="进入渗透任务工作台观察 AI 的推理与验证过程，确认后的漏洞会自动汇总到这里。"
          />
        ) : null}

        {workspaceId && findingsQuery.isSuccess && allFindings.length > 0 ? (
          viewMode === 'all' ? (
            <div className="rounded-2xl border border-slate-200/80 bg-white">
              <FindingsToolbar
                filters={filters}
                sort={sort}
                engagements={engagements}
                vulnClasses={vulnClasses}
                selectedCount={selectedIds.size}
                onFiltersChange={updateFilters}
                onSortChange={(next) => {
                  setSort(next)
                  setPage(1)
                }}
                onClearSelection={() => setSelectedIds(new Set())}
                onExport={onExport}
              />
              <FindingsTable rows={pageItems} {...tableProps} />
              <TablePagination
                page={safePage}
                pageSize={FINDINGS_PAGE_SIZE}
                total={total}
                onPageChange={setPage}
              />
            </div>
          ) : (
            <>
              <div className="rounded-2xl border border-slate-200/80 bg-white">
                <FindingsToolbar
                  filters={filters}
                  sort={sort}
                  engagements={engagements}
                  vulnClasses={vulnClasses}
                  selectedCount={selectedIds.size}
                  onFiltersChange={updateFilters}
                  onSortChange={setSort}
                  onClearSelection={() => setSelectedIds(new Set())}
                  onExport={onExport}
                />
              </div>
              {groups.length === 0 ? (
                <div className="rounded-2xl border border-slate-200/80 bg-white px-4 py-14 text-center text-[13px] text-slate-500">
                  没有符合当前筛选条件的漏洞
                </div>
              ) : (
                <div className="flex flex-col gap-4">
                  {groups.map((group) => (
                    <section
                      key={group.key}
                      aria-label={`${viewMode === 'engagement' ? '任务分组' : '资产分组'} ${group.label}`}
                      className="rounded-2xl border border-slate-200/80 bg-white"
                    >
                      <header className="flex items-center justify-between gap-3 border-b border-slate-200/70 px-5 py-4">
                        <h2 className="min-w-0 truncate text-[13px] font-semibold text-slate-900">
                          {group.label}
                        </h2>
                        <span className="shrink-0 text-[12px] text-slate-500 tabular-nums">
                          {group.items.length} 项漏洞
                        </span>
                      </header>
                      <FindingsTable
                        rows={group.items}
                        {...tableProps}
                        hideEngagementColumn={viewMode === 'engagement'}
                        hideAssetColumn={viewMode === 'asset'}
                      />
                    </section>
                  ))}
                </div>
              )}
            </>
          )
        ) : null}
      </div>

      {editTarget ? (
        <FindingEditDrawer
          open={Boolean(editTarget)}
          finding={editTarget}
          onClose={() => setEditTarget(null)}
          onSaved={() => {
            void refresh()
          }}
        />
      ) : null}
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="删除漏洞"
        description={
          <>
            确定删除漏洞「
            <span className="font-medium text-ink">{deleteTarget?.title}</span>
            」吗？删除后该漏洞及其关联的复测脚本将从列表隐藏，历史复测记录保留在数据库中。
          </>
        }
        confirmLabel="确认删除"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void onConfirmDelete()}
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
