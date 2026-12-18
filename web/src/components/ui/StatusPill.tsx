import { Badge, type Tone } from '@/components/ui/Badge'
import type { EngagementStatus } from '@/lib/enums'

const STATUS_TONE: Record<EngagementStatus, Tone> = {
  DRAFT: 'neutral',
  QUEUED: 'info',
  RUNNING: 'accent',
  PAUSED: 'warn',
  DEGRADED: 'warn',
  COMPLETED: 'ok',
  FAILED: 'danger',
  CANCELLED: 'neutral',
  ARCHIVED: 'neutral',
}

const STATUS_LABEL: Record<EngagementStatus, string> = {
  DRAFT: '草稿',
  QUEUED: '排队中',
  RUNNING: '运行中',
  PAUSED: '已暂停',
  DEGRADED: '降级',
  COMPLETED: '已完成',
  FAILED: '失败',
  CANCELLED: '已取消',
  ARCHIVED: '已归档',
}

export function engagementStatusLabel(status: string): string {
  return STATUS_LABEL[status as EngagementStatus] ?? status
}

export function engagementStatusTone(status: string): Tone {
  return STATUS_TONE[status as EngagementStatus] ?? 'neutral'
}

export function StatusPill({ status }: { status: string }) {
  return (
    <Badge tone={engagementStatusTone(status)}>
      <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
      {engagementStatusLabel(status)}
    </Badge>
  )
}
