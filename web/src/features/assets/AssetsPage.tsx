import { useEffect, useMemo, useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Plus, RefreshCw } from 'lucide-react'

import {
  bulkDeleteAssets,
  deleteAsset,
  queryAssetDimensions,
  queryAssets,
} from '@/api/assets'
import type { AssetDimension, AssetOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Notice } from '@/components/ui/Notice'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { TablePagination } from '@/components/ui/TablePagination'
import { AssetDetailDrawer } from '@/features/assets/AssetDetailDrawer'
import { AssetDimensionTabs } from '@/features/assets/AssetDimensionTabs'
import { AssetTable } from '@/features/assets/AssetTable'
import { defaultAssetDimension } from '@/features/assets/assetDimensions'
import { CreateAssetDialog } from '@/features/assets/CreateAssetDialog'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

const PAGE_SIZE = 20

export function AssetsPage() {
  const workspaceId = useWorkspaceId()
  const { can } = usePermissions()
  const canWrite = can('asset:write')
  const [dimension, setDimension] = useState<AssetDimension | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<AssetOut | null>(null)
  const [detailAsset, setDetailAsset] = useState<AssetOut | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<AssetOut | null>(null)
  const [bulkOpen, setBulkOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [selectedIds, setSelectedIds] = useState<ReadonlySet<string>>(new Set())
  const [page, setPage] = useState(1)

  useEffect(() => {
    setDimension(null)
    setPage(1)
    setSelectedIds(new Set())
  }, [workspaceId])

  const dimensionsQuery = useQuery({
    queryKey: ['assets', 'dimensions', workspaceId],
    queryFn: () => queryAssetDimensions(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })
  const counts = dimensionsQuery.data?.dimensions ?? null
  const totalAssets = dimensionsQuery.data?.total ?? 0
  const activeDimension = dimension ?? defaultAssetDimension(counts)

  const assetsQuery = useQuery({
    queryKey: ['assets', workspaceId, activeDimension, page],
    queryFn: () =>
      queryAssets(workspaceId ?? '', {
        query: 'risk >= 0',
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
        dimension: activeDimension,
      }),
    enabled: Boolean(workspaceId && !dimensionsQuery.isPending),
  })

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

  const refresh = async (): Promise<void> => {
    await Promise.all([assetsQuery.refetch(), dimensionsQuery.refetch()])
  }

  const switchDimension = (next: AssetDimension): void => {
    setDimension(next)
    setPage(1)
    setSelectedIds(new Set())
  }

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
      await refresh()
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
      await refresh()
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

  const loading = dimensionsQuery.isPending || assetsQuery.isPending

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-4 p-6 lg:p-8">
        {!workspaceId ? (
          <Notice tone="warn">
            尚未选择工作空间，请先前往{' '}
            <Link to="/settings" className="underline">
              设置 → 工作区
            </Link>{' '}
            创建工作空间。
          </Notice>
        ) : null}

        {assetsQuery.isError ? (
          <Notice tone="danger">
            资产加载失败：{errorMessage(assetsQuery.error, '请稍后重试')}
          </Notice>
        ) : null}
        {dimensionsQuery.isError ? (
          <Notice tone="danger">
            资产维度统计加载失败：{errorMessage(dimensionsQuery.error, '请点击刷新重试')}
          </Notice>
        ) : null}

        {workspaceId ? (
          <>
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="min-w-0">
                <h1 className="text-[18px] leading-tight font-semibold tracking-tight text-slate-900">
                  资产库
                </h1>
                <p className="mt-1 text-[12px] text-slate-500">
                  按根域名、子域名、IP、应用、服务与接口分层管理
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {selectedItems.length > 0 && canWrite ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setDeleteError(null)
                      setBulkOpen(true)
                    }}
                  >
                    批量删除（{selectedItems.length}）
                  </Button>
                ) : null}
                <span className="text-[12px] text-slate-500 tabular-nums">
                  共 <span className="font-medium text-slate-900">{totalAssets}</span>{' '}
                  项资产
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  loading={assetsQuery.isFetching || dimensionsQuery.isFetching}
                  icon={<RefreshCw className="size-3.5" aria-hidden="true" />}
                  onClick={() => void refresh()}
                >
                  刷新
                </Button>
                {canWrite ? (
                  <Button
                    size="sm"
                    variant="primary"
                    icon={<Plus className="size-3.5" aria-hidden="true" />}
                    onClick={() => {
                      setEditTarget(null)
                      setCreateOpen(true)
                    }}
                  >
                    新增资产
                  </Button>
                ) : null}
              </div>
            </div>

            <AssetDimensionTabs
              active={activeDimension}
              counts={counts ?? {}}
              onChange={switchDimension}
            />

            <div className="rounded-2xl border border-slate-200/80 bg-white">
              {loading ? (
                <div className="flex min-h-60 items-center justify-center p-6">
                  <CenteredSpinner label="正在加载资产…" />
                </div>
              ) : (
                <>
                  <AssetTable
                    items={items}
                    dimension={activeDimension}
                    canWrite={canWrite}
                    selectedIds={selectedIds}
                    onToggleRow={toggleOne}
                    onToggleAll={toggleAll}
                    onOpen={setDetailAsset}
                    onEdit={(asset) => {
                      setCreateOpen(false)
                      setEditTarget(asset)
                    }}
                    onDelete={(asset) => {
                      setDeleteError(null)
                      setDeleteTarget(asset)
                    }}
                  />
                  <TablePagination
                    page={Math.min(page, totalPages)}
                    pageSize={PAGE_SIZE}
                    total={total}
                    onPageChange={setPage}
                  />
                </>
              )}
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
              void refresh()
            }}
          />
          <AssetDetailDrawer
            asset={detailAsset}
            workspaceId={workspaceId}
            canWrite={canWrite}
            onClose={() => setDetailAsset(null)}
            onEdit={(asset) => {
              setDetailAsset(null)
              setCreateOpen(false)
              setEditTarget(asset)
            }}
          />
          <ConfirmDialog
            open={Boolean(deleteTarget)}
            title="删除资产"
            description={
              <>
                确定删除资产「
                <span className="font-medium text-slate-900">{deleteTarget?.identifier}</span>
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
                确定删除选中的{' '}
                <span className="font-medium text-slate-900">{selectedItems.length}</span>{' '}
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
