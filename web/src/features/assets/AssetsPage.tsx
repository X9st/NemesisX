import { useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Boxes, Plus } from 'lucide-react'

import { queryAssets } from '@/api/assets'
import type { AssetAggregates } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { ALL_ASSETS_QUERY, AssetDslInput } from '@/features/assets/AssetDslInput'
import { CreateAssetDialog } from '@/features/assets/CreateAssetDialog'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatNumber } from '@/lib/format'
import { assetSourceLabel, assetTypeLabel } from '@/lib/labels'

function AggregatesStrip({ aggregates }: { aggregates: AssetAggregates }) {
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-4">
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[11px] text-ink-subtle">命中总数</p>
        <p className="mt-0.5 font-mono text-base font-semibold text-ink tabular-nums">
          {formatNumber(aggregates.total)}
        </p>
      </div>
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[11px] text-ink-subtle">最高风险</p>
        <p className="mt-0.5 font-mono text-base font-semibold text-danger tabular-nums">
          {aggregates.max_risk !== null ? aggregates.max_risk.toFixed(1) : '—'}
        </p>
      </div>
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[11px] text-ink-subtle">平均风险</p>
        <p className="mt-0.5 font-mono text-base font-semibold text-ink tabular-nums">
          {aggregates.avg_risk !== null ? aggregates.avg_risk.toFixed(1) : '—'}
        </p>
      </div>
      <div className="bg-panel px-4 py-2.5">
        <p className="text-[11px] text-ink-subtle">类型分布</p>
        <div className="mt-1 flex flex-wrap gap-1">
          {Object.entries(aggregates.by_type).length === 0 ? (
            <span className="text-[11px] text-ink-subtle">—</span>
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
  const [query, setQuery] = useState(ALL_ASSETS_QUERY)
  const [lastSubmittedQuery, setLastSubmittedQuery] = useState(ALL_ASSETS_QUERY)
  const [createOpen, setCreateOpen] = useState(false)

  const assetsQuery = useQuery({
    queryKey: ['assets', workspaceId, query],
    queryFn: () =>
      queryAssets(workspaceId ?? '', { query, limit: 50, offset: 0 }),
    enabled: Boolean(workspaceId),
  })

  const onSubmit = (nextQuery: string): void => {
    if (!workspaceId) {
      return
    }
    setLastSubmittedQuery(nextQuery)
    if (nextQuery === query) {
      void assetsQuery.refetch()
      return
    }
    setQuery(nextQuery)
  }

  const result = assetsQuery.data ?? null
  const items = result?.items ?? []
  const queryLabel =
    lastSubmittedQuery === ALL_ASSETS_QUERY || lastSubmittedQuery.trim() === ''
      ? '全部资产'
      : lastSubmittedQuery

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-5 px-6 py-6 lg:px-8">
        <PageHeader
          title="资产库"
          description="通过高级筛选快速定位工作空间内的域名、IP、Web 应用与 API 接口，统一查看风险画像与来源。"
          actions={
            can('asset:write') && workspaceId ? (
              <Button
                variant="primary"
                icon={<Plus className="size-3.5" aria-hidden="true" />}
                onClick={() => setCreateOpen(true)}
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
              <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-2">
                <p className="min-w-0 truncate font-mono text-[11px] text-ink-subtle">
                  当前条件：<span className="text-ink-muted">{queryLabel}</span>
                </p>
                <span className="shrink-0 font-mono text-[11px] text-ink-subtle">
                  显示 {items.length} / {result.aggregates.total}
                </span>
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
                  <table className="w-full min-w-[820px] border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-line text-[11px] tracking-wide text-ink-subtle">
                        <th className="px-4 py-2.5 font-medium">类型</th>
                        <th className="px-3 py-2.5 font-medium">标识</th>
                        <th className="px-3 py-2.5 font-medium">主机</th>
                        <th className="px-3 py-2.5 font-medium">标签 / 技术栈</th>
                        <th className="px-3 py-2.5 text-right font-medium">风险</th>
                        <th className="px-4 py-2.5 font-medium">来源</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {items.map((asset) => (
                        <tr key={asset.id} className="transition-colors duration-150 hover:bg-panel-raised">
                          <td className="px-4 py-2.5">
                            <Badge tone="accent">{assetTypeLabel(asset.asset_type)}</Badge>
                          </td>
                          <td className="max-w-72 px-3 py-2.5">
                            <span className="block truncate font-mono text-[11px] text-ink" title={asset.identifier}>
                              {asset.identifier}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-[11px] text-ink-muted">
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
                                <span className="text-[11px] text-ink-subtle">—</span>
                              ) : null}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 text-right font-mono text-[11px] tabular-nums">
                            <span className={asset.risk_score >= 7 ? 'text-danger' : asset.risk_score >= 4 ? 'text-warn' : 'text-ink-muted'}>
                              {asset.risk_score.toFixed(1)}
                            </span>
                          </td>
                          <td className="px-4 py-2.5">
                            <Badge tone="neutral">{assetSourceLabel(asset.source)}</Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </>
        ) : null}
      </div>

      {workspaceId ? (
        <CreateAssetDialog
          open={createOpen}
          workspaceId={workspaceId}
          onClose={() => setCreateOpen(false)}
          onCreated={() => {
            void assetsQuery.refetch()
          }}
        />
      ) : null}
    </div>
  )
}
