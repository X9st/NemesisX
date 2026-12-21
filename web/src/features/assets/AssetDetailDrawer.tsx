import type { ReactNode } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Bug, Pencil } from 'lucide-react'

import { listFindings } from '@/api/findings'
import type { AssetOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { ShortId } from '@/components/ui/ShortId'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { CenteredSpinner } from '@/components/ui/Spinner'
import {
  findingStatusLabel,
  SEVERITY_LABEL,
  severityTone,
} from '@/lib/findingStatus'
import { formatDateTime, formatRelativeTime } from '@/lib/format'
import { assetSourceLabel, assetTypeLabel } from '@/lib/labels'

interface AssetDetailDrawerProps {
  asset: AssetOut | null
  workspaceId: string
  canWrite: boolean
  onClose: () => void
  onEdit: (asset: AssetOut) => void
}

function MetaItem({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[12px] text-slate-600">{label}</dt>
      <dd className="mt-1 text-[13px] break-words text-slate-900">{children}</dd>
    </div>
  )
}

/** Wide right-side drawer showing asset profile and related findings. */
export function AssetDetailDrawer({
  asset,
  workspaceId,
  canWrite,
  onClose,
  onEdit,
}: AssetDetailDrawerProps) {
  const findingsQuery = useQuery({
    queryKey: ['findings', workspaceId, 'asset', asset?.id],
    queryFn: () => listFindings(workspaceId),
    enabled: Boolean(asset && workspaceId),
  })

  const relatedFindings = (findingsQuery.data ?? []).filter(
    (finding) => finding.asset_id === asset?.id,
  )

  return (
    <SlideDrawer
      open={Boolean(asset)}
      title={asset ? asset.identifier : '资产详情'}
      description={
        asset ? `${assetTypeLabel(asset.asset_type)} · ${asset.normalized_host}` : undefined
      }
      headerActions={
        asset && canWrite ? (
          <Button
            size="sm"
            variant="secondary"
            icon={<Pencil className="size-3.5" aria-hidden="true" />}
            onClick={() => onEdit(asset)}
          >
            编辑资产
          </Button>
        ) : undefined
      }
      onClose={onClose}
    >
      {asset ? (
        <div className="flex flex-col gap-6">
          <section className="flex flex-col gap-4">
            <h3 className="text-[15px] font-semibold tracking-tight text-slate-900">资产信息</h3>
            <dl className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2">
              <MetaItem label="资产标识">
                <span className="font-mono break-all text-[13px]">{asset.identifier}</span>
              </MetaItem>
              <MetaItem label="资产类型">
                <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[12px] font-medium text-slate-700">
                  {assetTypeLabel(asset.asset_type)}
                </span>
              </MetaItem>
              <MetaItem label="主机">
                <span className="font-mono text-[13px]">{asset.normalized_host}</span>
              </MetaItem>
              <MetaItem label="端口">{asset.port ?? '—'}</MetaItem>
              <MetaItem label="风险评分">
                <span
                  className={
                    asset.risk_score >= 7
                      ? 'text-red-600'
                      : asset.risk_score >= 4
                        ? 'text-amber-600'
                        : 'text-slate-900'
                  }
                >
                  {asset.risk_score.toFixed(1)}
                </span>
              </MetaItem>
              <MetaItem label="来源">
                <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[12px] font-medium text-slate-700">
                  {assetSourceLabel(asset.source)}
                </span>
              </MetaItem>
              <MetaItem label="首次发现">{formatDateTime(asset.created_at)}</MetaItem>
              <MetaItem label="最近更新">
                {formatDateTime(asset.updated_at)}（{formatRelativeTime(asset.updated_at)}）
              </MetaItem>
              <MetaItem label="资产 ID">
                <ShortId id={asset.id} label="资产 ID" />
              </MetaItem>
              {asset.external_ref_id ? (
                <MetaItem label="外部引用 ID">
                  <span className="font-mono text-[13px]">{asset.external_ref_id}</span>
                </MetaItem>
              ) : null}
            </dl>
            <div className="flex flex-col gap-2 border-t border-slate-200/70 pt-4">
              <p className="text-[12px] text-slate-600">标签</p>
              <div className="flex flex-wrap gap-1.5">
                {asset.tags.length === 0 ? (
                  <span className="text-[13px] text-slate-600">无标签</span>
                ) : (
                  asset.tags.map((tag) => (
                    <Badge key={tag} tone="neutral">
                      {tag}
                    </Badge>
                  ))
                )}
              </div>
            </div>
            <div className="flex flex-col gap-2 border-t border-slate-200/70 pt-4">
              <p className="text-[12px] text-slate-600">技术栈</p>
              <div className="flex flex-wrap gap-1.5">
                {asset.tech_stack.length === 0 ? (
                  <span className="text-[13px] text-slate-600">未识别技术栈</span>
                ) : (
                  asset.tech_stack.map((tech) => (
                    <Badge key={tech} tone="neutral" mono>
                      {tech}
                    </Badge>
                  ))
                )}
              </div>
            </div>
          </section>

          <section className="flex flex-col gap-3 border-t border-slate-200/70 pt-5">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[15px] font-semibold tracking-tight text-slate-900">关联漏洞</h3>
              <span className="text-[12px] text-slate-600 tabular-nums">
                {relatedFindings.length} 条
              </span>
            </div>
            {findingsQuery.isPending ? (
              <CenteredSpinner label="正在加载关联漏洞…" />
            ) : relatedFindings.length === 0 ? (
              <EmptyState
                icon={<Bug className="size-4" aria-hidden="true" />}
                title="暂无关联漏洞"
                description="该资产目前没有记录到已确认或待确认的漏洞。"
              />
            ) : (
              <ul className="flex flex-col divide-y divide-slate-200/70">
                {relatedFindings.map((finding) => (
                  <li key={finding.id} className="flex flex-wrap items-center gap-2 py-3">
                    <Badge tone={severityTone(finding.severity)}>
                      {SEVERITY_LABEL[finding.severity] ?? finding.severity}
                    </Badge>
                    <span className="text-[12px] text-slate-600">
                      {findingStatusLabel(finding.status)}
                    </span>
                    <Link
                      to="/findings/$findingId"
                      params={{ findingId: finding.id }}
                      onClick={onClose}
                      className="min-w-0 flex-1 truncate text-[13px] font-medium text-slate-900 hover:text-slate-600"
                    >
                      {finding.title}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : null}
    </SlideDrawer>
  )
}
