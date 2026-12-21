import { useEffect, useRef } from 'react'
import { Link } from '@tanstack/react-router'
import { Activity, ArrowUpRight, LoaderCircle, RotateCcw, Trash2 } from 'lucide-react'

import type { FindingOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Select } from '@/components/ui/Field'
import { cn } from '@/components/ui/cn'
import {
  tableBodyRowClass,
  tableCellClass,
  tableClass,
  tableHeadCellClass,
  tableHeadRowClass,
} from '@/components/ui/tableStyles'
import {
  findingStatusOptions,
  findingSummaryText,
} from '@/features/findings/findingsCenterUtils'
import {
  FINDING_STATUS_LABEL,
  FINDING_STATUS_TONE,
  SEVERITY_LABEL,
} from '@/lib/findingStatus'
import { formatRelativeTime } from '@/lib/format'
import { vulnClassLabel } from '@/lib/labels'
import type { FindingStatus, Severity } from '@/lib/enums'

const SEVERITY_PILL: Record<string, string> = {
  CRITICAL: 'bg-red-600 text-white',
  HIGH: 'bg-red-50 text-red-700 ring-1 ring-red-200',
  MEDIUM: 'bg-amber-50 text-amber-700 ring-1 ring-amber-200',
  LOW: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  INFO: 'bg-slate-100 text-slate-600 ring-1 ring-slate-200',
}

const ACTION_BUTTON =
  'inline-flex h-7 items-center gap-1 rounded-md px-1.5 text-[13px] font-normal text-slate-600 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-45'

interface FindingsTableProps {
  rows: readonly FindingOut[]
  selectedIds: ReadonlySet<string>
  canTriage: boolean
  canRetest: boolean
  retestingId?: string | null
  assetLabel: (assetId: string) => string
  engagementName: (engagementId: string) => string
  hideEngagementColumn?: boolean
  hideAssetColumn?: boolean
  onToggleRow: (id: string) => void
  onToggleAll: () => void
  onOpen: (finding: FindingOut) => void
  onDelete: (finding: FindingOut) => void
  onRetest: (finding: FindingOut) => void
  onStatusChange: (finding: FindingOut, status: FindingStatus) => void
}

function SelectAllCheckbox({
  rows,
  selectedIds,
  onToggleAll,
}: {
  rows: readonly FindingOut[]
  selectedIds: ReadonlySet<string>
  onToggleAll: () => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  const selectedCount = rows.filter((row) => selectedIds.has(row.id)).length
  const allSelected = rows.length > 0 && selectedCount === rows.length
  const someSelected = selectedCount > 0 && !allSelected

  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = someSelected
    }
  }, [someSelected])

  return (
    <input
      ref={ref}
      type="checkbox"
      aria-label="选择全部漏洞"
      checked={allSelected}
      disabled={rows.length === 0}
      onChange={onToggleAll}
      className="size-4 cursor-pointer accent-slate-900 disabled:cursor-not-allowed"
    />
  )
}

export function FindingsTable({
  rows,
  selectedIds,
  canTriage,
  canRetest,
  retestingId = null,
  assetLabel,
  engagementName,
  hideEngagementColumn = false,
  hideAssetColumn = false,
  onToggleRow,
  onToggleAll,
  onOpen,
  onDelete,
  onRetest,
  onStatusChange,
}: FindingsTableProps) {
  const columnCount =
    7 +
    (canTriage ? 1 : 0) +
    (hideEngagementColumn ? 0 : 1) +
    (hideAssetColumn ? 0 : 1)

  return (
    <div className="overflow-x-auto">
      <table className={cn(tableClass, 'min-w-[1080px]')}>
        <thead>
          <tr className={tableHeadRowClass}>
            {canTriage ? (
              <th className={cn(tableHeadCellClass, 'w-10 px-4')}>
                <SelectAllCheckbox
                  rows={rows}
                  selectedIds={selectedIds}
                  onToggleAll={onToggleAll}
                />
              </th>
            ) : null}
            <th className={cn(tableHeadCellClass, 'w-[84px]')}>严重度</th>
            <th className={cn(tableHeadCellClass, 'min-w-[280px]')}>漏洞名称</th>
            {!hideAssetColumn ? (
              <th className={cn(tableHeadCellClass, 'w-[180px]')}>资产</th>
            ) : null}
            <th className={cn(tableHeadCellClass, 'w-[136px]')}>状态</th>
            {!hideEngagementColumn ? (
              <th className={cn(tableHeadCellClass, 'w-[150px]')}>所属任务</th>
            ) : null}
            <th className={cn(tableHeadCellClass, 'w-[96px]')}>时间</th>
            <th className={cn(tableHeadCellClass, 'w-[172px] text-right')}>操作</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.length === 0 ? (
            <tr>
              <td
                colSpan={columnCount}
                className="px-4 py-14 text-center text-[13px] text-slate-500"
              >
                没有符合当前筛选条件的漏洞
              </td>
            </tr>
          ) : (
            rows.map((finding) => {
              const severityClass =
                SEVERITY_PILL[finding.severity as Severity] ?? SEVERITY_PILL.INFO
              const evidenceCount = finding.evidence_count ?? 0
              const summary = findingSummaryText(finding)
              return (
                <tr
                  key={finding.id}
                  data-testid="finding-row"
                  onClick={() => onOpen(finding)}
                  className={cn(tableBodyRowClass, 'cursor-pointer')}
                >
                  {canTriage ? (
                    <td
                      className={cn(tableCellClass, 'w-10 px-4')}
                      onClick={(event) => event.stopPropagation()}
                    >
                      <input
                        type="checkbox"
                        aria-label={`选择漏洞 ${finding.title}`}
                        checked={selectedIds.has(finding.id)}
                        onChange={() => onToggleRow(finding.id)}
                        className="size-4 cursor-pointer accent-slate-900"
                      />
                    </td>
                  ) : null}
                  <td className={cn(tableCellClass, 'w-[84px] whitespace-nowrap')}>
                    <span
                      className={cn(
                        'inline-flex items-center rounded-md px-2 py-0.5 text-[12px] leading-none font-medium whitespace-nowrap',
                        severityClass,
                      )}
                    >
                      {SEVERITY_LABEL[finding.severity]}
                    </span>
                  </td>
                  <td className={cn(tableCellClass, 'min-w-[280px] max-w-[420px]')}>
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation()
                        onOpen(finding)
                      }}
                      className="block w-full min-w-0 text-left"
                    >
                      <span className="block truncate text-[13px] font-semibold text-slate-900 hover:text-slate-600">
                        {finding.title}
                      </span>
                      <span
                        className="mt-1 block truncate text-[12px] font-normal text-slate-500"
                        title={summary}
                      >
                        {vulnClassLabel(finding.vuln_class)} · {summary}
                      </span>
                      <span className="mt-1 flex items-center gap-1 text-[12px] font-normal text-slate-500">
                        <Activity className="size-3 text-slate-400" aria-hidden="true" />
                        流量证据 {evidenceCount} 条
                      </span>
                    </button>
                  </td>
                  {!hideAssetColumn ? (
                    <td className={cn(tableCellClass, 'w-[180px]')}>
                      <span
                        className="block max-w-[160px] truncate font-mono text-[12px] text-slate-700"
                        title={assetLabel(finding.asset_id)}
                      >
                        {assetLabel(finding.asset_id)}
                      </span>
                    </td>
                  ) : null}
                  <td
                    className={cn(tableCellClass, 'w-[136px] whitespace-nowrap')}
                    onClick={(event) => event.stopPropagation()}
                  >
                    {canTriage ? (
                      <Select
                        aria-label={`更新状态 ${finding.title}`}
                        value={finding.status}
                        onChange={(event) => {
                          if (event.target.value !== finding.status) {
                            onStatusChange(finding, event.target.value as FindingStatus)
                          }
                        }}
                        className="w-[116px]! [&>button]:h-8!"
                      >
                        {findingStatusOptions(finding.status).map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <Badge tone={FINDING_STATUS_TONE[finding.status]}>
                        {FINDING_STATUS_LABEL[finding.status]}
                      </Badge>
                    )}
                  </td>
                  {!hideEngagementColumn ? (
                    <td
                      className={cn(tableCellClass, 'w-[150px]')}
                      onClick={(event) => event.stopPropagation()}
                    >
                      <Link
                        to="/engagements/$eid"
                        params={{ eid: finding.engagement_id }}
                        title={engagementName(finding.engagement_id)}
                        className="block max-w-[130px] truncate text-[13px] text-slate-700 transition-colors duration-150 hover:text-slate-900 hover:underline"
                      >
                        {engagementName(finding.engagement_id)}
                      </Link>
                    </td>
                  ) : null}
                  <td
                    className={cn(
                      tableCellClass,
                      'w-[96px] text-[12px] whitespace-nowrap text-slate-500 tabular-nums',
                    )}
                    title={finding.updated_at}
                  >
                    {formatRelativeTime(finding.updated_at)}
                  </td>
                  <td
                    className={cn(tableCellClass, 'w-[172px] text-right whitespace-nowrap')}
                    onClick={(event) => event.stopPropagation()}
                  >
                    <div className="flex items-center justify-end gap-0.5">
                      {canRetest ? (
                        <button
                          type="button"
                          aria-label={`复测 ${finding.title}`}
                          title="发起漏洞复测"
                          disabled={retestingId === finding.id}
                          onClick={() => onRetest(finding)}
                          className={ACTION_BUTTON}
                        >
                          {retestingId === finding.id ? (
                            <LoaderCircle
                              className="size-3.5 animate-spin"
                              aria-hidden="true"
                            />
                          ) : (
                            <RotateCcw className="size-3.5" aria-hidden="true" />
                          )}
                          复测
                        </button>
                      ) : null}
                      <button
                        type="button"
                        aria-label={`深入 ${finding.title}`}
                        title="查看完整漏洞报告"
                        onClick={() => onOpen(finding)}
                        className={ACTION_BUTTON}
                      >
                        <ArrowUpRight className="size-3.5" aria-hidden="true" />
                        深入
                      </button>
                      {canTriage ? (
                        <button
                          type="button"
                          aria-label={`删除 ${finding.title}`}
                          title="删除漏洞"
                          onClick={() => onDelete(finding)}
                          className="inline-flex size-7 items-center justify-center rounded-md text-slate-500 transition-colors duration-150 hover:bg-red-50 hover:text-red-600"
                        >
                          <Trash2 className="size-3.5" aria-hidden="true" />
                        </button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              )
            })
          )}
        </tbody>
      </table>
    </div>
  )
}
