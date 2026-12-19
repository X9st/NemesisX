import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown, Download, Eye, Pencil, Play, Trash2 } from 'lucide-react'
import { Link } from '@tanstack/react-router'

import type { EngagementOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { IconButton, iconActionClass } from '@/components/ui/IconButton'
import { ShortId } from '@/components/ui/ShortId'
import { StatusPill } from '@/components/ui/StatusPill'
import { TablePagination } from '@/components/ui/TablePagination'
import { cn } from '@/components/ui/cn'
import {
  tableBodyRowClass,
  tableCellClass,
  tableClass,
  tableHeadCellClass,
  tableHeadRowClass,
} from '@/components/ui/tableStyles'
import {
  EDIT_LOCKED_TOOLTIP,
  FINDING_BUCKETS,
  PAGE_SIZE,
  canEditConfig,
  engagementDurationSeconds,
  engagementSummary,
  toggleSpecFor,
  type SortKey,
  type SortState,
  type ToggleSpec,
} from '@/features/engagements/engagementListUtils'
import {
  formatCompactDateTime,
  formatCompactDuration,
  formatTokenUsage,
  summarizeTokens,
} from '@/lib/format'
import { operationModeLabel, operationModeTone } from '@/lib/labels'

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
}: {
  label: string
  sortKey: SortKey
  sort: SortState | null
  onSort: (key: SortKey) => void
}) {
  const active = sort?.key === sortKey
  const Icon = !active ? ArrowUpDown : sort?.direction === 'asc' ? ArrowUp : ArrowDown
  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      className="inline-flex items-center gap-1 font-medium transition-colors hover:text-ink"
      title={`按${label}排序`}
      aria-label={`按${label}排序`}
    >
      {label}
      <Icon
        className={cn('size-3.5', active ? 'text-accent' : 'text-ink-subtle')}
        aria-hidden="true"
      />
    </button>
  )
}

function EngagementNameCell({
  engagement,
  canManage,
  onRename,
}: {
  engagement: EngagementOut
  canManage: boolean
  onRename: (engagement: EngagementOut, name: string) => Promise<boolean>
}) {
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(engagement.name)
  const [saving, setSaving] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const savingRef = useRef(false)

  useEffect(() => {
    if (editing) {
      inputRef.current?.focus()
      inputRef.current?.select()
    }
  }, [editing])

  const startEditing = (): void => {
    setValue(engagement.name)
    setEditing(true)
  }

  const cancel = (): void => {
    if (savingRef.current) {
      return
    }
    setEditing(false)
    setValue(engagement.name)
  }

  const commit = async (): Promise<void> => {
    if (savingRef.current) {
      return
    }
    const next = value.trim()
    if (!next || next === engagement.name) {
      cancel()
      return
    }
    savingRef.current = true
    setSaving(true)
    const saved = await onRename(engagement, next)
    savingRef.current = false
    setSaving(false)
    if (saved) {
      setEditing(false)
    } else {
      inputRef.current?.focus()
    }
  }

  const idLine = (
    <div className="mt-0.5 font-mono text-[12px] text-ink-subtle">
      <ShortId id={engagement.id} label="任务 ID" />
    </div>
  )

  if (editing) {
    return (
      <td className={cn(tableCellClass, 'px-4')}>
        <input
          ref={inputRef}
          value={value}
          disabled={saving}
          aria-label={`重命名 ${engagement.name}`}
          maxLength={200}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void commit()
            } else if (event.key === 'Escape') {
              event.preventDefault()
              cancel()
            }
          }}
          onBlur={cancel}
          className="h-7 w-44 rounded-md border border-accent/60 bg-panel-raised px-2 text-[13px] font-medium text-ink outline-none transition-colors focus:border-accent disabled:opacity-60"
        />
        {idLine}
      </td>
    )
  }

  return (
    <td className={cn(tableCellClass, 'px-4')}>
      <div className="flex min-w-0 items-center gap-1.5">
        <Link
          to="/engagements/$eid"
          params={{ eid: engagement.id }}
          className="block max-w-[200px] truncate font-medium text-ink hover:text-accent"
        >
          {engagement.name}
        </Link>
        {canManage ? (
          <button
            type="button"
            aria-label={`重命名 ${engagement.name}`}
            title="快捷改名"
            onClick={startEditing}
            className="rounded-md p-1 text-ink-subtle opacity-0 transition hover:bg-panel-raised hover:text-ink group-hover:opacity-100 focus-visible:opacity-100"
          >
            <Pencil className="size-3.5" aria-hidden="true" />
          </button>
        ) : null}
      </div>
      {idLine}
    </td>
  )
}

interface EngagementsTableProps {
  items: readonly EngagementOut[]
  total: number
  page: number
  sort: SortState | null
  canManage: boolean
  canExport: boolean
  controllingId: string | null
  exportingId: string | null
  onSort: (key: SortKey) => void
  onPageChange: (page: number) => void
  onControl: (engagement: EngagementOut, action: ToggleSpec['action']) => void
  onEdit: (engagement: EngagementOut) => void
  onRename: (engagement: EngagementOut, name: string) => Promise<boolean>
  onRequestDelete: (engagement: EngagementOut) => void
  onExport: (engagement: EngagementOut) => void
}

export function EngagementsTable({
  items,
  total,
  page,
  sort,
  canManage,
  canExport,
  controllingId,
  exportingId,
  onSort,
  onPageChange,
  onControl,
  onEdit,
  onRename,
  onRequestDelete,
  onExport,
}: EngagementsTableProps) {
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-panel">
      <div className="overflow-x-auto">
        <table className={cn(tableClass, 'min-w-[1120px]')}>
          <thead>
            <tr className={tableHeadRowClass}>
              <th className={cn(tableHeadCellClass, 'px-4')}>任务名称</th>
              <th className={tableHeadCellClass}>目标 / 描述</th>
              <th className={tableHeadCellClass}>
                <SortHeader label="状态" sortKey="status" sort={sort} onSort={onSort} />
              </th>
              <th className={tableHeadCellClass}>验证模式</th>
              <th className={tableHeadCellClass}>
                <span
                  title="按严重 / 高危 / 中危 / 低危顺序显示未删除漏洞数量"
                  className="cursor-help"
                >
                  漏洞 严/高/中/低
                </span>
              </th>
              <th className={tableHeadCellClass}>
                <span className="inline-flex items-center gap-1.5">
                  <SortHeader
                    label="创建时间"
                    sortKey="created_at"
                    sort={sort}
                    onSort={onSort}
                  />
                  <span className="text-ink-subtle">/</span>
                  <SortHeader
                    label="运行时长"
                    sortKey="duration"
                    sort={sort}
                    onSort={onSort}
                  />
                </span>
              </th>
              <th className={cn(tableHeadCellClass, 'text-right')}>Token 用量</th>
              <th className={cn(tableHeadCellClass, 'px-4 text-right')}>操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {items.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-10 text-center text-sm text-ink-muted">
                  没有匹配当前搜索或筛选条件的渗透任务
                </td>
              </tr>
            ) : (
              items.map((engagement) => {
                const summary = engagementSummary(engagement)
                const counts = {
                  critical: engagement.finding_counts?.critical ?? 0,
                  high: engagement.finding_counts?.high ?? 0,
                  medium: engagement.finding_counts?.medium ?? 0,
                  low: engagement.finding_counts?.low ?? 0,
                }
                const toggle = toggleSpecFor(engagement)
                const ToggleIcon = toggle?.icon ?? Play
                const duration = engagementDurationSeconds(engagement)
                const countsTitle = FINDING_BUCKETS.map(
                  (bucket) => `${bucket.label} ${counts[bucket.key]}`,
                ).join(' · ')
                return (
                  <tr
                    key={engagement.id}
                    className={cn(tableBodyRowClass, 'group')}
                    data-testid="engagement-row"
                  >
                    <EngagementNameCell
                      engagement={engagement}
                      canManage={canManage}
                      onRename={onRename}
                    />
                    <td className={tableCellClass}>
                      <p
                        className="max-w-[220px] truncate text-[13px] text-ink-muted"
                        title={summary.title || undefined}
                      >
                        {summary.text}
                      </p>
                    </td>
                    <td className={tableCellClass}>
                      <StatusPill status={engagement.status} />
                    </td>
                    <td className={tableCellClass}>
                      <Badge tone={operationModeTone(engagement.operation_mode)}>
                        {operationModeLabel(engagement.operation_mode)}
                      </Badge>
                    </td>
                    <td className={tableCellClass}>
                      <div
                        className="flex items-center font-mono text-[13px] tabular-nums"
                        title={countsTitle}
                        aria-label={`漏洞统计：${countsTitle}`}
                      >
                        {FINDING_BUCKETS.map((bucket, index) => (
                          <span key={bucket.key} className="inline-flex items-center">
                            {index > 0 ? (
                              <span className="mx-1 text-ink-subtle" aria-hidden="true">
                                /
                              </span>
                            ) : null}
                            <span
                              className={
                                counts[bucket.key] > 0 ? bucket.tone : 'text-ink-subtle'
                              }
                            >
                              {counts[bucket.key]}
                            </span>
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className={tableCellClass}>
                      <p className="font-mono text-[13px] text-ink-muted tabular-nums">
                        {formatCompactDateTime(engagement.created_at)}
                      </p>
                      <p className="mt-0.5 font-mono text-[12px] text-ink-subtle tabular-nums">
                        {formatCompactDuration(duration)}
                      </p>
                    </td>
                    <td className={cn(tableCellClass, 'text-right')}>
                      <span
                        className="font-mono text-[13px] text-ink-muted tabular-nums"
                        title={`总 Token：${summarizeTokens(engagement.token_usage)}`}
                      >
                        {formatTokenUsage(engagement.token_usage)}
                      </span>
                    </td>
                    <td className={cn(tableCellClass, 'px-4')}>
                      <div className="flex items-center justify-end gap-1.5">
                        <Link
                          to="/engagements/$eid"
                          params={{ eid: engagement.id }}
                          className={iconActionClass('neutral')}
                          aria-label={`进入工作台 ${engagement.name}`}
                          title="进入工作台"
                        >
                          <Eye className="size-4" aria-hidden="true" />
                        </Link>
                        {canManage ? (
                          <IconButton
                            icon={ToggleIcon}
                            label={
                              toggle
                                ? `${toggle.label} ${engagement.name}`
                                : `启动任务 ${engagement.name}`
                            }
                            title={
                              toggle ? toggle.title : '任务已结束，无法启动或暂停'
                            }
                            disabled={!toggle || controllingId !== null}
                            loading={controllingId === engagement.id}
                            onClick={() => {
                              if (toggle) {
                                onControl(engagement, toggle.action)
                              }
                            }}
                          />
                        ) : null}
                        {canManage ? (
                          <span
                            className="inline-flex"
                            title={
                              canEditConfig(engagement.status)
                                ? undefined
                                : EDIT_LOCKED_TOOLTIP
                            }
                          >
                            <IconButton
                              icon={Pencil}
                              label={`编辑配置 ${engagement.name}`}
                              title={
                                canEditConfig(engagement.status)
                                  ? '编辑配置'
                                  : EDIT_LOCKED_TOOLTIP
                              }
                              disabled={!canEditConfig(engagement.status)}
                              onClick={() => onEdit(engagement)}
                            />
                          </span>
                        ) : null}
                        {canExport ? (
                          <IconButton
                            icon={Download}
                            label={`导出任务包 ${engagement.name}`}
                            title="导出任务包"
                            loading={exportingId === engagement.id}
                            onClick={() => onExport(engagement)}
                          />
                        ) : null}
                        {canManage ? (
                          <IconButton
                            icon={Trash2}
                            tone="danger"
                            label={`删除 ${engagement.name}`}
                            title="删除任务"
                            onClick={() => onRequestDelete(engagement)}
                          />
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
      <TablePagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        onPageChange={onPageChange}
      />
    </div>
  )
}
