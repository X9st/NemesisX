import type { EngagementStatus } from '@/lib/enums'

const STATUS_DOT: Record<EngagementStatus, string> = {
  DRAFT: 'bg-slate-400',
  QUEUED: 'bg-sky-500',
  RUNNING: 'bg-emerald-500',
  PAUSED: 'bg-amber-500',
  DEGRADED: 'bg-amber-500',
  COMPLETED: 'bg-emerald-500',
  FAILED: 'bg-red-500',
  CANCELLED: 'bg-slate-400',
  ARCHIVED: 'bg-slate-400',
}

const STATUS_LABEL: Record<EngagementStatus, string> = {
  DRAFT: '草稿',
  QUEUED: '排队中',
  RUNNING: '运行中',
  PAUSED: '已暂停',
  DEGRADED: '目标异常已降速',
  COMPLETED: '已完成',
  FAILED: '执行失败',
  CANCELLED: '已终止',
  ARCHIVED: '已归档',
}

export function engagementStatusLabel(status: string): string {
  return STATUS_LABEL[status as EngagementStatus] ?? status
}

export function StatusPill({ status }: { status: string }) {
  const dot = STATUS_DOT[status as EngagementStatus] ?? 'bg-slate-400'
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md border border-slate-200/80 bg-slate-100 px-2 py-0.5 text-[12px] leading-none font-medium whitespace-nowrap text-slate-700">
      <span className={`size-1.5 rounded-full ${dot}`} aria-hidden="true" />
      {engagementStatusLabel(status)}
    </span>
  )
}
