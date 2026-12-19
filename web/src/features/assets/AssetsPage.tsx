import { useEffect, useMemo, useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Boxes, Pencil, Plus, Trash2 } from 'lucide-react'

import { bulkDeleteAssets, deleteAsset, queryAssets } from '@/api/assets'
import type { AssetAggregates, AssetOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { IconButton } from '@/components/ui/IconButton'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { TablePagination } from '@/components/ui/TablePagination'
import { cn } from '@/components/ui/cn'
import {
  tableBodyRowClass,
  tableClass,
  tableHeadRowClass,
} from '@/components/ui/tableStyles'
import { ALL_ASSETS_QUERY, AssetDslInput } from '@/features/assets/AssetDslInput'
import { CreateAssetDialog } from '@/features/assets/CreateAssetDialog'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatNumber } from '@/lib/format'
import { assetSourceLabel, assetTypeLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

const PAGE_SIZE = 20

function AggregatesStrip({ aggregates }: { aggregates: AssetAggregates }) {
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-4">
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[13px] text-ink-subtle">命中总数</p>
        <p className="mt-0.5 font-mono text-base font-semibold text-ink tabular-nums">
          {formatNumber(aggregates.total)}
        </p>
      </div>
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[13px] text-ink-subtle">最高风险</p>
        <p className="mt-0.5 font-mono text-base font-semibold text-danger tabular-nums">
          {aggregates.max_risk !== null ? aggregates.max_risk.toFixed(1) : '—'}
        </p>
      </div>
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[13px] text-ink-subtle">平均风险</p>
        <p className="mt-0.5 font-mono text-base font-semibold text-ink tabular-nums">
          {aggregates.avg_risk !== null ? aggregates.avg_risk.toFixed(1) : '—'}
        </p>
      </div>
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[13px] text-ink-subtle">类型分布</p>
        <div className="mt-1 flex flex-wrap gap-1">
          {Object.entries(aggregates.by_type).length === 0 ? (
            <span className="text-[13px] text-ink-subtle">—</span>
          ) : (
            Object.entries(aggregates.by_type).map(([type, count]) => (
              <Badge key={type} tone="neutral">
                {assetTypeLabel(type)} {count}
              </Badge>
            ))
          )}
        </div>
      </div>
    </div>
  )
}

export function AssetsPage() {
  const workspaceId = useWorkspaceId()
  const { can } = usePermissions()
  const canWrite = can('asset:write')
  const [query, setQuery] = useState(ALL_ASSETS_QUERY)
  const [lastSubmittedQuery, setLastSubmittedQuery] = useState(ALL_ASSETS_QUERY)
  const [createOpen, setCreateOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<AssetOut | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<AssetOut | null>(null)
  const [bulkOpen, setBulkOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [selectedIds, setSelectedIds] = useState<ReadonlySet<string>>(new Set())
  const [page, setPage] = useState(1)

  const assetsQuery = useQuery({
    queryKey: ['assets', workspaceId, query, page],
    queryFn: () =>
      queryAssets(workspaceId ?? '', {
        query,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      }),
    enabled: Boolean(workspaceId),
  })

  const onSubmit = (nextQuery: string): void => {
    if (!workspaceId) {
      return
    }
    setLastSubmittedQuery(nextQuery)
    setSelectedIds(new Set())
    setPage(1)
    if (nextQuery === query) {
      void assetsQuery.refetch()
      return
    }
    setQuery(nextQuery)
  }

  const result = assetsQuery.data ?? null
  const items = useMemo(() => result?.items ?? [], [result])
  const total = result?.aggregates.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages)
    }
  }, [page, totalPages])
  const selectedItems = useMemo(
    () => items.filter((item) => selectedIds.has(item.id)),
    [items, selectedIds],
  )

  useEffect(() => {
    setSelectedIds((current) => {
      if (current.size === 0) {
        return current
      }
      const next = new Set<string>()
      for (const item of items) {
        if (current.has(item.id)) {
          next.add(item.id)
        }
      }
      return next.size === current.size ? current : next
    })
  }, [items])

  const queryLabel =
    lastSubmittedQuery === ALL_ASSETS_QUERY || lastSubmittedQuery.trim() === ''
      ? '全部资产'
      : lastSubmittedQuery

  const toggleAll = (): void => {
    if (selectedItems.length === items.length) {
      setSelectedIds(new Set())
    } else {
      setSelectedIds(new Set(items.map((item) => item.id)))
    }
  }

  const toggleOne = (assetId: string): void => {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (next.has(assetId)) {
        next.delete(assetId)
      } else {
        next.add(assetId)
      }
      return next
    })
  }

  const closeDelete = (): void => {
    if (!deleting) {
      setDeleteError(null)
      setDeleteTarget(null)
      setBulkOpen(false)
    }
  }

  const onConfirmDelete = async (): Promise<void> => {
    if (!workspaceId || !deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteAsset(workspaceId, deleteTarget.id)
      await assetsQuery.refetch()
      setSelectedIds((current) => {
        const next = new Set(current)
        next.delete(deleteTarget.id)
        return next
      })
      toast.success(`已删除资产「${deleteTarget.identifier}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除资产失败'))
    } finally {
      setDeleting(false)
    }
  }

  const onConfirmBulkDelete = async (): Promise<void> => {
    if (!workspaceId || selectedItems.length === 0) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      const response = await bulkDeleteAssets(workspaceId, {
        asset_ids: selectedItems.map((item) => item.id),
      })
      await assetsQuery.refetch()
      setSelectedIds(new Set())
      setBulkOpen(false)
      toast.success(`已批量删除 ${response.deleted} 个资产`)
    } catch (err) {
      setDeleteError(errorMessage(err, '批量删除资产失败'))
    } finally {
      setDeleting(false)
    }
  }

  const bulkNames = selectedItems
    .slice(0, 5)
    .map((item) => item.identifier)
    .join('、')

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-6 px-6 py-8 lg:px-10">
        <PageHeader
          title="资产库"
          description="通过高级筛选快速定位工作空间内的域名、IP、Web 应用与 API 接口，统一查看风险画像与来源。"
          actions={
            canWrite && workspaceId ? (
              <Button
                variant="primary"
                icon={<Plus className="size-3.5" aria-hidden="true" />}
                onClick={() => {
                  setEditTarget(null)
                  setCreateOpen(true)
                }}
              >
                新建资产
              </Button>
            ) : null
          }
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

        <AssetDslInput
          onSubmit={onSubmit}
          loading={assetsQuery.isFetching}
          disabled={!workspaceId}
        />

        {assetsQuery.isError ? (
          <Notice tone="danger">
            筛选失败：{errorMessage(assetsQuery.error, '请检查筛选条件语法或稍后重试')}
          </Notice>
        ) : null}

        {workspaceId && assetsQuery.isPending ? (
          <CenteredSpinner label="正在加载资产…" />
        ) : null}

        {result ? (
          <>
            <AggregatesStrip aggregates={result.aggregates} />
            <div className="overflow-hidden rounded-lg border border-line bg-panel">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2">
                <p className="min-w-0 truncate font-mono text-[13px] text-ink-subtle">
                  当前条件：<span className="text-ink-muted">{queryLabel}</span>
                </p>
                <div className="flex shrink-0 items-center gap-3">
                  {canWrite && selectedItems.length > 0 ? (
                    <Button
                      size="sm"
                      variant="danger"
                      icon={<Trash2 className="size-3" aria-hidden="true" />}
                      onClick={() => {
                        setDeleteError(null)
                        setBulkOpen(true)
                      }}
                    >
                      批量删除（{selectedItems.length}）
                    </Button>
                  ) : null}
                  <span className="font-mono text-[13px] text-ink-subtle">
                    显示 {items.length} / {result.aggregates.total}
                  </span>
                </div>
              </div>
              {items.length === 0 ? (
                <div className="p-6">
                  <EmptyState
                    icon={<Boxes className="size-4" aria-hidden="true" />}
                    title="没有符合条件的资产"
                    description="尝试放宽筛选条件，例如清空搜索框直接查看全部资产，或点击右上角「新建资产」手工录入。"
                  />
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className={cn(tableClass, 'min-w-[980px]')}>
                    <thead>
                      <tr className={tableHeadRowClass}>
                        {canWrite ? (
                          <th className="w-10 px-4 py-2.5">
                            <input
                              type="checkbox"
                              aria-label="选择全部资产"
                              checked={items.length > 0 && selectedItems.length === items.length}
                              onChange={toggleAll}
                              className="accent-accent"
                            />
                          </th>
                        ) : null}
                        <th className="px-4 py-2.5 font-medium">类型</th>
                        <th className="px-3 py-2.5 font-medium">标识</th>
                        <th className="px-3 py-2.5 font-medium">主机</th>
                        <th className="px-3 py-2.5 font-medium">标签 / 技术栈</th>
                        <th className="px-3 py-2.5 text-right font-medium">风险</th>
                        <th className="px-4 py-2.5 font-medium">来源</th>
                        {canWrite ? <th className="px-4 py-2.5 text-right font-medium">操作</th> : null}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {items.map((asset) => (
                        <tr key={asset.id} className={tableBodyRowClass}>
                          {canWrite ? (
                            <td className="px-4 py-2.5">
                              <input
                                type="checkbox"
                                aria-label={`选择资产 ${asset.identifier}`}
                                checked={selectedIds.has(asset.id)}
                                onChange={() => toggleOne(asset.id)}
                                className="accent-accent"
                              />
                            </td>
                          ) : null}
                          <td className="px-4 py-2.5">
                            <Badge tone="accent">{assetTypeLabel(asset.asset_type)}</Badge>
                          </td>
                          <td className="max-w-72 px-3 py-2.5">
                            <span className="block truncate font-mono text-[13px] text-ink" title={asset.identifier}>
                              {asset.identifier}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-[13px] text-ink-muted">
                            {asset.normalized_host}
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="flex flex-wrap gap-1">
                              {asset.tags.map((tag) => (
                                <Badge key={`tag-${tag}`} tone="neutral">
                                  {tag}
                                </Badge>
                              ))}
                              {asset.tech_stack.map((tech) => (
                                <Badge key={`tech-${tech}`} tone="info" mono>
                                  {tech}
                                </Badge>
                              ))}
                              {asset.tags.length === 0 && asset.tech_stack.length === 0 ? (
                                <span className="text-[13px] text-ink-subtle">—</span>
                              ) : null}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono text-[13px] tabular-nums">
                            <span className={asset.risk_score >= 7 ? 'text-danger' : asset.risk_score >= 4 ? 'text-warn' : 'text-ink-muted'}>
                              {asset.risk_score.toFixed(1)}
                            </span>
                          </td>
                          <td className="px-4 py-2.5">
                            <Badge tone="neutral">{assetSourceLabel(asset.source)}</Badge>
                          </td>
                          {canWrite ? (
                            <td className="px-4 py-2.5">
                              <div className="flex items-center justify-end gap-1.5">
                                <IconButton
                                  icon={Pencil}
                                  label={`编辑 ${asset.identifier}`}
                                  title="编辑资产"
                                  onClick={() => {
                                    setCreateOpen(false)
                                    setEditTarget(asset)
                                  }}
                                />
                                <IconButton
                                  icon={Trash2}
                                  tone="danger"
                                  label={`删除 ${asset.identifier}`}
                                  title="删除资产"
                                  onClick={() => {
                                    setDeleteError(null)
                                    setDeleteTarget(asset)
                                  }}
                                />
                              </div>
                            </td>
                          ) : null}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <TablePagination
                page={Math.min(page, totalPages)}
                pageSize={PAGE_SIZE}
                total={total}
                onPageChange={setPage}
              />
            </div>
          </>
        ) : null}
      </div>

      {workspaceId ? (
        <>
          <CreateAssetDialog
            open={createOpen || Boolean(editTarget)}
            workspaceId={workspaceId}
            asset={editTarget}
            onClose={() => {
              setCreateOpen(false)
              setEditTarget(null)
            }}
            onCreated={() => {
              void assetsQuery.refetch()
            }}
          />
          <ConfirmDialog
            open={Boolean(deleteTarget)}
            title="删除资产"
            description={
              <>
                确定删除资产「
                <span className="font-medium text-ink">{deleteTarget?.identifier}</span>
                」吗？删除后该资产将从资产库与筛选结果中隐藏，关联漏洞记录会保留。
              </>
            }
            confirmLabel="确认删除"
            loading={deleting}
            error={deleteTarget ? deleteError : null}
            onConfirm={() => void onConfirmDelete()}
            onClose={closeDelete}
          />
          <ConfirmDialog
            open={bulkOpen}
            title="批量删除资产"
            width="md"
            description={
              <>
                确定删除选中的 <span className="font-medium text-ink">{selectedItems.length}</span>{' '}
                个资产吗？将同时隐藏：{bulkNames}
                {selectedItems.length > 5 ? ` 等 ${selectedItems.length} 个资产` : ''}。
              </>
            }
            confirmLabel={`确认删除（${selectedItems.length}）`}
            loading={deleting}
            error={bulkOpen ? deleteError : null}
            onConfirm={() => void onConfirmBulkDelete()}
            onClose={closeDelete}
          />
        </>
      ) : null}
    </div>
  )
}
