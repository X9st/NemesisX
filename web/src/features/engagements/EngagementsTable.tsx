import { useEffect, useRef, useState } from 'react'
import {
  Archive,
  ArchiveRestore,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Download,
  Eye,
  Pencil,
  Play,
  Trash2,
} from 'lucide-react'
import { Link } from '@tanstack/react-router'

import type { EngagementOut } from '@/api/types'
import { IconButton, iconActionClass } from '@/components/ui/IconButton'
import { ShortId } from '@/components/ui/ShortId'
import { StatusPill } from '@/components/ui/StatusPill'
import { TablePagination } from '@/components/ui/TablePagination'
import { TokenUsage } from '@/components/ui/TokenUsage'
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
  canEditConfig,
  engagementDurationSeconds,
  engagementSummary,
  isBlockedFromDelete,
  toggleSpecFor,
  type SortKey,
  type SortState,
  type ToggleSpec,
} from '@/features/engagements/engagementListUtils'
import {
  formatCompactDateTime,
  formatCompactDuration,
  summarizeTokens,
} from '@/lib/format'
import { operationModeLabel } from '@/lib/labels'

function SortHeader({
  label,
  displayLabel,
  sortKey,
  sort,
  onSort,
}: {
  label: string
  displayLabel?: string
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
      {displayLabel ?? label}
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
    <div className="mt-0.5 text-[12px] text-ink-subtle">
      <ShortId id={engagement.id} label="任务 ID" />
    </div>
  )

  if (editing) {
    return (
      <td className={cn(tableCellClass, 'w-[168px] max-w-[168px] px-4')}>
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
          className="h-7 w-full min-w-0 rounded-md border border-accent/60 bg-panel-raised px-2 text-[13px] font-medium text-ink outline-none transition-colors focus:border-accent disabled:opacity-60"
        />
        {idLine}
      </td>
    )
  }

  return (
    <td className={cn(tableCellClass, 'w-[168px] max-w-[168px] px-4')}>
      <div className="flex min-w-0 items-center gap-1.5">
        <Link
          to="/engagements/$eid"
          params={{ eid: engagement.id }}
          className="block min-w-0 flex-1 truncate font-medium text-ink hover:text-accent"
        >
          {engagement.name}
        </Link>
        {canManage ? (
          <button
            type="button"
            aria-label={`重命名 ${engagement.name}`}
            title="快捷改名"
            onClick={startEditing}
            className="shrink-0 rounded-md p-1 text-ink-subtle opacity-0 transition hover:bg-panel-raised hover:text-ink group-hover:opacity-100 focus-visible:opacity-100"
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
  pageSize: number
  pageSizeOptions: readonly number[]
  sort: SortState | null
  canManage: boolean
  canExport: boolean
  selectedIds: ReadonlySet<string>
  controllingId: string | null
  exportingId: string | null
  archivingId: string | null
  onSort: (key: SortKey) => void
  onArchive: (engagement: EngagementOut, action: 'archive' | 'unarchive') => void
  onPageChange: (page: number) => void
  onPageSizeChange: (pageSize: number) => void
  onToggleSelect: (engagement: EngagementOut) => void
  onToggleSelectAll: (items: readonly EngagementOut[]) => void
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
  pageSize,
  pageSizeOptions,
  sort,
  canManage,
  canExport,
  selectedIds,
  controllingId,
  exportingId,
  archivingId,
  onSort,
  onArchive,
  onPageChange,
  onPageSizeChange,
  onToggleSelect,
  onToggleSelectAll,
  onControl,
  onEdit,
  onRename,
  onRequestDelete,
  onExport,
}: EngagementsTableProps) {
  const headerCheckboxRef = useRef<HTMLInputElement>(null)
  const showSelection = canManage
  const selectableItems = items.filter((item) => !isBlockedFromDelete(item.status))
  const selectedOnPage = selectableItems.filter((item) => selectedIds.has(item.id)).length
  const allSelected = selectableItems.length > 0 && selectedOnPage === selectableItems.length

  useEffect(() => {
    if (headerCheckboxRef.current) {
      headerCheckboxRef.current.indeterminate = selectedOnPage > 0 && !allSelected
    }
  }, [selectedOnPage, allSelected])

  return (
    <>
      <div className="overflow-x-auto">
        <table className={cn(tableClass, 'min-w-[1190px] table-fixed')}>
          <thead>
            <tr className={tableHeadRowClass}>
              {showSelection ? (
                <th className={cn(tableHeadCellClass, 'w-10 px-2.5')}>
                  <input
                    ref={headerCheckboxRef}
                    type="checkbox"
                    aria-label="选择当前页全部任务"
                    checked={allSelected}
                    disabled={selectableItems.length === 0}
                    onChange={() => onToggleSelectAll(selectableItems)}
                    className="size-4 cursor-pointer accent-slate-900 disabled:cursor-not-allowed disabled:opacity-35"
                  />
                </th>
              ) : null}
              <th className={cn(tableHeadCellClass, 'w-[168px] px-4')}>任务名称</th>
              <th className={tableHeadCellClass}>目标 / 描述</th>
              <th className={cn(tableHeadCellClass, 'w-[96px] whitespace-nowrap')}>
                <SortHeader label="状态" sortKey="status" sort={sort} onSort={onSort} />
              </th>
              <th className={cn(tableHeadCellClass, 'w-[116px] whitespace-nowrap')}>验证模式</th>
              <th className={cn(tableHeadCellClass, 'w-[104px] whitespace-nowrap')}>
                <span
                  title="按严重 / 高危 / 中危 / 低危顺序显示未删除漏洞数量"
                  className="cursor-help whitespace-nowrap"
                >
                  漏洞
                </span>
              </th>
              <th className={cn(tableHeadCellClass, 'w-[140px] whitespace-nowrap')}>
                <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                  <SortHeader
                    label="创建时间"
                    displayLabel="创建"
                    sortKey="created_at"
                    sort={sort}
                    onSort={onSort}
                  />
                  <span className="text-ink-subtle">/</span>
                  <SortHeader
                    label="运行时长"
                    displayLabel="时长"
                    sortKey="duration"
                    sort={sort}
                    onSort={onSort}
                  />
                </span>
              </th>
              <th className={cn(tableHeadCellClass, 'w-[220px] whitespace-nowrap text-right')}>
                Token
              </th>
              <th
                className={cn(
                  tableHeadCellClass,
                  'w-[204px] min-w-[204px] text-right whitespace-nowrap',
                )}
              >
                操作
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {items.length === 0 ? (
              <tr>
                <td
                  colSpan={showSelection ? 9 : 8}
                  className="px-4 py-10 text-center text-[13px] text-slate-600"
                >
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
                const blockedFromDelete = isBlockedFromDelete(engagement.status)
                const selectable = showSelection && !blockedFromDelete
                return (
                  <tr
                    key={engagement.id}
                    className={cn(tableBodyRowClass, 'group')}
                    data-testid="engagement-row"
                  >
                    {showSelection ? (
                      <td className="w-10 px-2.5 py-2 align-middle">
                        <input
                          type="checkbox"
                          aria-label={`选择任务 ${engagement.name}`}
                          checked={selectedIds.has(engagement.id)}
                          disabled={!selectable}
                          title={
                            blockedFromDelete
                              ? '任务正在运行或处于活动状态，请先停止或取消后再删除'
                              : undefined
                          }
                          onChange={() => onToggleSelect(engagement)}
                          className="size-4 cursor-pointer accent-slate-900 disabled:cursor-not-allowed disabled:opacity-35"
                        />
                      </td>
                    ) : null}
                    <EngagementNameCell
                      engagement={engagement}
                      canManage={canManage}
                      onRename={onRename}
                    />
                    <td className={cn(tableCellClass, 'min-w-0')}>
                      <p
                        className="truncate text-[13px] text-ink-muted"
                        title={summary.title || undefined}
                      >
                        {summary.text}
                      </p>
                    </td>
                    <td className={cn(tableCellClass, 'w-[96px] whitespace-nowrap')}>
                      <StatusPill status={engagement.status} />
                    </td>
                    <td className={cn(tableCellClass, 'w-[116px] whitespace-nowrap')}>
                      <span
                        className={cn(
                          'inline-flex items-center rounded-md px-1.5 py-0.5 text-[12px] font-medium whitespace-nowrap',
                          engagement.operation_mode === 'ACTIVE_VERIFY'
                            ? 'bg-amber-50 text-amber-700'
                            : 'bg-slate-100 text-slate-600',
                        )}
                      >
                        {operationModeLabel(engagement.operation_mode)}
                      </span>
                    </td>
                    <td className={cn(tableCellClass, 'w-[104px] whitespace-nowrap')}>
                      <div
                        className="flex items-center whitespace-nowrap text-[13px] font-normal tabular-nums"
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
                    <td className={cn(tableCellClass, 'w-[140px] whitespace-nowrap')}>
                      <p className="text-[13px] whitespace-nowrap text-ink-muted tabular-nums">
                        {formatCompactDateTime(engagement.created_at)}
                      </p>
                      <p className="mt-0.5 text-[12px] whitespace-nowrap text-ink-subtle tabular-nums">
                        {formatCompactDuration(duration)}
                      </p>
                    </td>
                    <td
                      className={cn(
                        tableCellClass,
                        'w-[220px] whitespace-nowrap text-right',
                      )}
                    >
                      <TokenUsage
                        usage={engagement.token_usage}
                        className="text-[13px]"
                        title={`总 Token：${summarizeTokens(engagement.token_usage)}`}
                      />
                    </td>
                    <td
                      className={cn(
                        tableCellClass,
                        'w-[204px] min-w-[204px] whitespace-nowrap',
                      )}
                    >
                      <div className="flex items-center justify-end gap-0.5">
                        <Link
                          to="/engagements/$eid"
                          params={{ eid: engagement.id }}
                          className={iconActionClass('neutral', 'bare')}
                          aria-label={`进入工作台 ${engagement.name}`}
                          title="进入工作台"
                        >
                          <Eye className="size-4" aria-hidden="true" />
                        </Link>
                        {canManage ? (
                          <IconButton
                            variant="bare"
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
                              variant="bare"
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
                            variant="bare"
                            icon={Download}
                            label={`导出任务包 ${engagement.name}`}
                            title="导出任务包"
                            loading={exportingId === engagement.id}
                            onClick={() => onExport(engagement)}
                          />
                        ) : null}
                        {canManage && engagement.status === 'ARCHIVED' ? (
                          <IconButton
                            variant="bare"
                            icon={ArchiveRestore}
                            label={`取消归档 ${engagement.name}`}
                            title="取消归档，恢复到归档前的状态"
                            loading={archivingId === engagement.id}
                            onClick={() => onArchive(engagement, 'unarchive')}
                          />
                        ) : null}
                        {canManage && engagement.status !== 'ARCHIVED' ? (
                          <IconButton
                            variant="bare"
                            icon={Archive}
                            label={`归档 ${engagement.name}`}
                            title={
                              blockedFromDelete
                                ? '任务正在运行或处于活动状态，请先停止或取消任务后再归档'
                                : '归档任务'
                            }
                            disabled={blockedFromDelete || archivingId !== null}
                            loading={archivingId === engagement.id}
                            onClick={() => onArchive(engagement, 'archive')}
                          />
                        ) : null}
                        {canManage ? (
                          <IconButton
                            variant="bare"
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
        pageSize={pageSize}
        pageSizeOptions={pageSizeOptions}
        onPageSizeChange={onPageSizeChange}
        total={total}
        onPageChange={onPageChange}
      />
    </>
  )
}
