import { Download, Search } from 'lucide-react'

import type { EngagementOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Field'
import { cn } from '@/components/ui/cn'
import {
  SEVERITY_QUICK_FILTERS,
  SORT_OPTIONS,
  type FindingFilterState,
  type FindingsSort,
} from '@/features/findings/findingsCenterUtils'
import { FINDING_STATUSES } from '@/lib/enums'
import { FINDING_STATUS_LABEL } from '@/lib/findingStatus'

interface FindingsToolbarProps {
  filters: FindingFilterState
  sort: FindingsSort
  engagements: readonly EngagementOut[]
  vulnClasses: readonly { value: string; label: string }[]
  selectedCount: number
  onFiltersChange: (patch: Partial<FindingFilterState>) => void
  onSortChange: (sort: FindingsSort) => void
  onClearSelection: () => void
  onExport: () => void
}

export function FindingsToolbar({
  filters,
  sort,
  engagements,
  vulnClasses,
  selectedCount,
  onFiltersChange,
  onSortChange,
  onClearSelection,
  onExport,
}: FindingsToolbarProps) {
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-slate-200/70 px-4 py-3">
      <div className="relative min-w-[200px] max-w-xs flex-1">
        <Search
          className="pointer-events-none absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-slate-400"
          aria-hidden="true"
        />
        <input
          type="search"
          aria-label="搜索漏洞"
          placeholder="检索漏洞内容..."
          value={filters.search}
          onChange={(event) => onFiltersChange({ search: event.target.value })}
          className="h-9 w-full rounded-lg border border-slate-200 bg-white pr-3 pl-8 text-[13px] text-slate-900 transition-colors duration-150 placeholder:text-slate-400 hover:border-slate-300 focus:border-slate-400 focus:outline-none"
        />
      </div>

      <div
        role="group"
        aria-label="按严重度快捷筛选"
        className="inline-flex items-center gap-0.5 rounded-lg bg-slate-100 p-0.5"
      >
        {SEVERITY_QUICK_FILTERS.map((option) => {
          const selected = filters.severity === option.value
          return (
            <button
              key={option.label}
              type="button"
              aria-pressed={selected}
              onClick={() => onFiltersChange({ severity: option.value })}
              className={cn(
                'inline-flex h-8 items-center rounded-md px-2.5 text-[13px] font-medium transition-colors duration-150',
                selected
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900',
              )}
            >
              {option.label}
            </button>
          )
        })}
      </div>

      <Select
        aria-label="按状态过滤"
        value={filters.status}
        onChange={(event) => onFiltersChange({ status: event.target.value })}
        className="w-32!"
      >
        <option value="">全部状态</option>
        {FINDING_STATUSES.map((status) => (
          <option key={status} value={status}>
            {FINDING_STATUS_LABEL[status]}
          </option>
        ))}
      </Select>

      <Select
        aria-label="按漏洞类型过滤"
        value={filters.vulnClass}
        onChange={(event) => onFiltersChange({ vulnClass: event.target.value })}
        className="w-36!"
      >
        <option value="">全部类型</option>
        {vulnClasses.map((item) => (
          <option key={item.value} value={item.value}>
            {item.label}
          </option>
        ))}
      </Select>

      <Select
        aria-label="按渗透任务过滤"
        value={filters.engagementId}
        onChange={(event) => onFiltersChange({ engagementId: event.target.value })}
        className="w-40!"
      >
        <option value="">全部任务</option>
        {engagements.map((engagement) => (
          <option key={engagement.id} value={engagement.id}>
            {engagement.name}
          </option>
        ))}
      </Select>

      <Select
        aria-label="排序方式"
        value={sort}
        onChange={(event) => onSortChange(event.target.value as FindingsSort)}
        className="w-32!"
      >
        {SORT_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </Select>

      {selectedCount > 0 ? (
        <span className="inline-flex items-center gap-1.5 text-[12px] text-slate-500">
          已选 <span className="font-medium text-slate-900">{selectedCount}</span> 项
          <button
            type="button"
            onClick={onClearSelection}
            className="rounded px-1 text-slate-500 underline-offset-2 hover:text-slate-900 hover:underline"
          >
            清除
          </button>
        </span>
      ) : null}

      <Button
        variant="secondary"
        size="sm"
        aria-label="导出漏洞"
        title="导出当前筛选结果为 CSV"
        className="ml-auto h-9 w-9 border-slate-200! px-0!"
        icon={<Download className="size-4" aria-hidden="true" />}
        onClick={onExport}
      />
    </div>
  )
}
