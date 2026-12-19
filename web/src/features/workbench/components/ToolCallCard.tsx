import { useMemo, useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronRight, Code2, Network, Terminal, XCircle } from 'lucide-react'

import type { CheckpointOut } from '@/api/types'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { Notice } from '@/components/ui/Notice'
import { cn } from '@/components/ui/cn'
import { buildToolCallModel } from '@/features/workbench/conversationUtils'
import { formatDuration } from '@/lib/format'
import type { TrafficEntry } from '@/stores/eventStore'

interface ToolCallCardProps {
  checkpoint: CheckpointOut
  traffic: readonly TrafficEntry[]
  selected?: boolean
  onInspect: (tab: 'traffic' | 'source') => void
}

const ACTION_BUTTON =
  'flex size-6 shrink-0 items-center justify-center rounded-md text-ink-subtle transition-colors duration-150 hover:bg-panel-raised hover:text-ink'

export function ToolCallCard({
  checkpoint,
  traffic,
  selected = false,
  onInspect,
}: ToolCallCardProps) {
  const [expanded, setExpanded] = useState(false)
  const model = useMemo(
    () => buildToolCallModel(checkpoint, traffic),
    [checkpoint, traffic],
  )
  const statusLabel = model.success
    ? '调用成功'
    : model.blocked
      ? '已被安全护栏拦截'
      : '调用失败'

  return (
    <div
      data-testid="tool-call-card"
      className={cn(
        'rounded-lg border bg-panel transition-colors duration-150',
        selected ? 'border-accent/60 ring-1 ring-accent/20' : 'border-line',
      )}
    >
      <div className="flex items-center gap-0.5 px-1.5 py-1">
        <button
          type="button"
          aria-expanded={expanded}
          aria-label={`${expanded ? '收起' : '展开'}工具调用 ${model.toolName}`}
          onClick={() => setExpanded((value) => !value)}
          className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 py-1 text-left transition-colors duration-150 hover:bg-panel-raised"
        >
          {expanded ? (
            <ChevronDown className="size-3.5 shrink-0 text-ink-subtle" aria-hidden="true" />
          ) : (
            <ChevronRight className="size-3.5 shrink-0 text-ink-subtle" aria-hidden="true" />
          )}
          <Terminal className="size-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
          <span className="shrink-0 font-mono text-[13px] font-medium text-ink">
            {model.toolName}
          </span>
          <span
            className="min-w-0 flex-1 truncate font-mono text-[12px] text-ink-subtle"
            title={model.argsSummary}
          >
            {model.argsSummary}
          </span>
          <span className="shrink-0 font-mono text-[12px] text-ink-subtle tabular-nums">
            {model.durationMs !== null ? formatDuration(model.durationMs) : '—'}
          </span>
          {model.statusCode !== null && !model.blocked ? (
            <span
              className={cn(
                'shrink-0 rounded px-1 py-0.5 font-mono text-[12px] leading-none',
                model.statusCode >= 500
                  ? 'bg-danger/10 text-danger'
                  : model.statusCode >= 400
                    ? 'bg-warn/10 text-warn'
                    : 'bg-ok/10 text-ok',
              )}
            >
              {model.statusCode}
            </span>
          ) : null}
          <span
            role="img"
            aria-label={statusLabel}
            title={statusLabel}
            className="shrink-0"
          >
            {model.success ? (
              <CheckCircle2 className="size-4 text-ok" aria-hidden="true" />
            ) : (
              <XCircle className="size-4 text-danger" aria-hidden="true" />
            )}
          </span>
        </button>
        <button
          type="button"
          aria-label={`查看 HTTP 流量 ${model.toolName}`}
          title="查看关联 HTTP 流量"
          onClick={() => onInspect('traffic')}
          className={ACTION_BUTTON}
        >
          <Network className="size-3.5" aria-hidden="true" />
        </button>
        {model.hasSource ? (
          <button
            type="button"
            aria-label={`查看源码 ${model.toolName}`}
            title="查看关联源码"
            onClick={() => onInspect('source')}
            className={ACTION_BUTTON}
          >
            <Code2 className="size-3.5" aria-hidden="true" />
          </button>
        ) : null}
      </div>

      {expanded ? (
        <div className="flex flex-col gap-2.5 border-t border-line px-3 py-2.5">
          {model.error ? <Notice tone="danger">{model.error}</Notice> : null}
          {model.blocked ? (
            <Notice tone="warn">安全护栏已拦截该请求，未产生真实出站流量。</Notice>
          ) : null}
          <div>
            <p className="mb-1 text-[12px] font-semibold tracking-wide text-ink-subtle">
              入参
            </p>
            <JsonBlock value={model.args} copyable maxHeightClass="max-h-52" />
          </div>
          <div>
            <p className="mb-1 text-[12px] font-semibold tracking-wide text-ink-subtle">
              结果
            </p>
            <JsonBlock value={model.result} copyable maxHeightClass="max-h-52" />
          </div>
        </div>
      ) : null}
    </div>
  )
}
