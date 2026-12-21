import type { LucideIcon } from 'lucide-react'
import { Pause, Play } from 'lucide-react'

import type { EngagementOut } from '@/api/types'
import { ENGAGEMENT_STATUSES, type EngagementStatus } from '@/lib/enums'

export const PAGE_SIZE = 20
export const PAGE_SIZE_OPTIONS = [10, 20, 50] as const

export const EDIT_LOCKED_TOOLTIP =
  '任务已启动，执行配置不可修改（可在名称旁快捷改名，或在工作台内新建分支调整方向）'

/** Only DRAFT engagements may edit execution configuration after creation. */
export function canEditConfig(status: EngagementStatus): boolean {
  return status === 'DRAFT'
}

const TERMINAL_STATUSES: ReadonlySet<EngagementStatus> = new Set([
  'COMPLETED',
  'FAILED',
  'CANCELLED',
  'ARCHIVED',
])

const STATUS_ORDER = new Map<EngagementStatus, number>(
  ENGAGEMENT_STATUSES.map((status, index) => [status, index]),
)

export type SortKey = 'status' | 'created_at' | 'duration'
export type SortDirection = 'asc' | 'desc'

export interface SortState {
  key: SortKey
  direction: SortDirection
}

export const FINDING_BUCKETS = [
  { key: 'critical', label: '严重', tone: 'text-sev-critical' },
  { key: 'high', label: '高危', tone: 'text-sev-high' },
  { key: 'medium', label: '中危', tone: 'text-sev-medium' },
  { key: 'low', label: '低危', tone: 'text-sev-low' },
] as const

export interface ToggleSpec {
  action: 'start' | 'resume' | 'pause'
  label: string
  title: string
  icon: LucideIcon
}

export function readSearchFlag(value: unknown): boolean {
  return value === '1' || value === 'true'
}

export function isBlockedFromDelete(status: EngagementStatus): boolean {
  return !TERMINAL_STATUSES.has(status) && status !== 'DRAFT'
}

export function engagementDurationSeconds(engagement: EngagementOut): number | null {
  if (engagement.status === 'DRAFT') {
    return null
  }
  const start = new Date(engagement.created_at).getTime()
  if (Number.isNaN(start)) {
    return null
  }
  const end = TERMINAL_STATUSES.has(engagement.status)
    ? new Date(engagement.updated_at).getTime()
    : Date.now()
  if (Number.isNaN(end)) {
    return null
  }
  return Math.max(0, Math.floor((end - start) / 1000))
}

export function toggleSpecFor(engagement: EngagementOut): ToggleSpec | null {
  switch (engagement.status) {
    case 'DRAFT':
      return { action: 'start', label: '启动任务', title: '启动任务', icon: Play }
    case 'PAUSED':
      return { action: 'resume', label: '继续任务', title: '继续任务', icon: Play }
    case 'QUEUED':
    case 'RUNNING':
    case 'DEGRADED':
      return { action: 'pause', label: '暂停任务', title: '暂停任务', icon: Pause }
    default:
      return null
  }
}

export function engagementSummary(engagement: EngagementOut): { text: string; title: string } {
  const target = engagement.description?.trim() ?? ''
  const note =
    typeof engagement.safety_policy?.note === 'string'
      ? engagement.safety_policy.note.trim()
      : ''
  const parts: string[] = []
  if (target) {
    parts.push(`目标：${target}`)
  }
  if (note) {
    parts.push(`描述：${note}`)
  }
  return { text: target || note || '—', title: parts.join('\n') }
}

export function sortEngagements(
  items: readonly EngagementOut[],
  sort: SortState | null,
): EngagementOut[] {
  if (!sort) {
    return [...items]
  }
  const sorted = [...items]
  sorted.sort((a, b) => {
    let comparison = 0
    if (sort.key === 'status') {
      comparison = (STATUS_ORDER.get(a.status) ?? 99) - (STATUS_ORDER.get(b.status) ?? 99)
    } else if (sort.key === 'created_at') {
      comparison = new Date(a.created_at).getTime() - new Date(b.created_at).getTime()
    } else {
      comparison =
        (engagementDurationSeconds(a) ?? -1) - (engagementDurationSeconds(b) ?? -1)
    }
    if (comparison === 0) {
      comparison = new Date(a.created_at).getTime() - new Date(b.created_at).getTime()
    }
    return sort.direction === 'asc' ? comparison : -comparison
  })
  return sorted
}

export function filterEngagements(
  items: readonly EngagementOut[],
  options: { search: string; statusFilter: string; modeFilter: string },
): EngagementOut[] {
  const term = options.search.trim().toLowerCase()
  return items.filter((engagement) => {
    if (options.statusFilter && engagement.status !== options.statusFilter) {
      return false
    }
    if (options.modeFilter && engagement.operation_mode !== options.modeFilter) {
      return false
    }
    if (!term) {
      return true
    }
    const note =
      typeof engagement.safety_policy?.note === 'string' ? engagement.safety_policy.note : ''
    return [engagement.name, engagement.description ?? '', note, engagement.id].some(
      (value) => value.toLowerCase().includes(term),
    )
  })
}
