import { useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useMutation } from '@tanstack/react-query'
import { Boxes, Plus } from 'lucide-react'

import { queryAssets } from '@/api/assets'
import type { AssetAggregates, AssetQueryData } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { AssetDslInput } from '@/features/assets/AssetDslInput'
import { CreateAssetDialog } from '@/features/assets/CreateAssetDialog'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatNumber } from '@/lib/format'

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
              <Badge key={type} tone="neutral" mono>
                {type} {count}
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
  const [result, setResult] = useState<AssetQueryData | null>(null)
  const [lastQuery, setLastQuery] = useState('')
  const [createOpen, setCreateOpen] = useState(false)

  const queryMutation = useMutation({
    mutationFn: (query: string) => queryAssets(workspaceId ?? '', { query, limit: 50, offset: 0 }),
    onSuccess: (data, query) => {
      setResult(data)
      setLastQuery(query)
    },
  })

  const onSubmit = (query: string): void => {
    if (!workspaceId) {
      return
    }
    queryMutation.mutate(query)
  }

  const items = result?.items ?? []

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-6 py-6">
        <PageHeader
          eyebrow="Assets"
          title="全局资产库"
          description="使用类 SQL 的资产 DSL 检索工作空间内的域名、IP、Web 应用与 API 端点。"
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

        <AssetDslInput onSubmit={onSubmit} loading={queryMutation.isPending} disabled={!workspaceId} />

        {queryMutation.isError ? (
          <Notice tone="danger">
            检索失败：{errorMessage(queryMutation.error, '请检查 DSL 语法或稍后重试')}
          </Notice>
        ) : null}

        {result ? (
          <>
            <AggregatesStrip aggregates={result.aggregates} />
            <div className="overflow-hidden rounded-lg border border-line bg-panel">
              <div className="flex items-center justify-between gap-2 border-b border-line px-4 py-2">
                <p className="font-mono text-[11px] text-ink-subtle">
                  query: <span className="text-ink-muted">{lastQuery}</span>
                </p>
                <span className="font-mono text-[11px] text-ink-subtle">
                  显示 {items.length} / {result.aggregates.total}
                </span>
              </div>
              {items.length === 0 ? (
                <div className="p-6">
                  <EmptyState
                    icon={<Boxes className="size-4" aria-hidden="true" />}
                    title="没有命中的资产"
                    description="尝试放宽条件，例如仅按 asset_type 过滤。"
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
                            <Badge tone="accent" mono>
                              {asset.asset_type}
                            </Badge>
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
                            <Badge tone="neutral" mono>
                              {asset.source}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </>
        ) : (
          <EmptyState
            icon={<Boxes className="size-4" aria-hidden="true" />}
            title="输入 DSL 开始检索"
            description='例如：asset_type = WEB_APP && tags contains "prod"，或 risk_score >= 7。也可点击右上角「新建资产」手工录入。'
          />
        )}
      </div>

      {workspaceId ? (
        <CreateAssetDialog
          open={createOpen}
          workspaceId={workspaceId}
          onClose={() => setCreateOpen(false)}
          onCreated={() => {
            if (lastQuery) {
              queryMutation.mutate(lastQuery)
            }
          }}
        />
      ) : null}
    </div>
  )
}
