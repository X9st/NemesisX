import { CircleExclamationPoint, X } from 'lucide-react'

import { Badge } from '@/components/ui/Badge'
import { cn } from '@/components/ui/cn'
import { gatewayAlertLabel } from '@/lib/labels'
import { useEventStore } from '@/stores/eventStore'

interface BreakerBannerProps {
  status: string
  terminalReason: string | null
}

const DANGER_ALERT_HINTS = ['WAF', 'OUT_OF_SCOPE', 'READ_ONLY', 'TARGET_DEGRADED']

export function BreakerBanner({ status, terminalReason }: BreakerBannerProps) {
  const alerts = useEventStore((state) => state.alerts)
  const dismissAlert = useEventStore((state) => state.dismissAlert)
  const stalled = status === 'PAUSED' && terminalReason === 'STALLED'

  if (alerts.length === 0 && !stalled) {
    return null
  }

  const latest = alerts.length > 0 ? alerts[alerts.length - 1] : null
  const danger = latest
    ? DANGER_ALERT_HINTS.some((hint) => latest.alert_type.toUpperCase().includes(hint))
    : false

  return (
    <div className="border-b border-line bg-panel px-3 py-1.5">
      <div
        role="alert"
        className={cn(
          'flex flex-wrap items-center gap-2 rounded-md border px-3 py-1.5 text-xs',
          danger
            ? 'border-danger/30 bg-danger/10 text-danger'
            : 'border-warn/30 bg-warn/10 text-warn',
        )}
      >
        <CircleExclamationPoint className="size-3.5 shrink-0" aria-hidden="true" />
        {stalled ? (
          <span className="font-medium">检测到重复动作，任务已自动暂停（防死循环保护）</span>
        ) : null}
        {latest ? (
          <>
            <Badge tone={danger ? 'danger' : 'warn'}>
              {gatewayAlertLabel(latest.alert_type)}
            </Badge>
            <span className="font-mono text-[11px]">{latest.host || '—'}</span>
            <span className="min-w-0 flex-1 truncate" title={latest.detail}>
              {latest.detail || '安全护栏触发熔断或告警'}
            </span>
            {latest.metric_value !== null ? (
              <span className="font-mono text-[11px] opacity-80">
                {latest.metric_value.toFixed(2)}
              </span>
            ) : null}
            <button
              type="button"
              onClick={() => dismissAlert(latest.eventId)}
              aria-label="关闭告警"
              className="shrink-0 rounded p-0.5 transition-colors duration-150 hover:bg-black/10"
            >
              <X className="size-3" aria-hidden="true" />
            </button>
          </>
        ) : null}
      </div>
      {alerts.length > 1 ? (
        <p className="mt-1 px-1 text-[11px] text-ink-subtle">
          另有 {alerts.length - 1} 条安全护栏告警待确认
        </p>
      ) : null}
    </div>
  )
}
