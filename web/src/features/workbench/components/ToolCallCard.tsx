import { useMemo, useState } from 'react'
import {
  CheckCircle2,
  ChevronRight,
  Code2,
  Network,
  PanelRightOpen,
  Terminal,
  XCircle,
} from 'lucide-react'

import type { CheckpointOut } from '@/api/types'
import { Notice } from '@/components/ui/Notice'
import { cn } from '@/components/ui/cn'
import { buildToolCallModel, readString } from '@/features/workbench/conversationUtils'
import { ROLE_META, checkpointRole } from '@/features/workbench/roleStyles'
import { summaryCardClass } from '@/features/workbench/summaryStyles'
import { formatDuration } from '@/lib/format'
import { blockReasonLabel } from '@/lib/labels'
import type { TrafficEntry } from '@/stores/eventStore'

export interface ToolCallCardProps {
  checkpoint: CheckpointOut
  traffic: readonly TrafficEntry[]
  selected?: boolean
  branchName?: string
  onInspect: (tab: 'traffic' | 'source') => void
  onSelectCheckpoint?: (checkpointId: string) => void
}

const ACTION_BUTTON =
  'flex size-6 shrink-0 items-center justify-center rounded-md text-slate-500 opacity-0 transition-opacity duration-150 hover:bg-slate-100 hover:text-slate-900 focus-visible:opacity-100 group-hover:opacity-100'

function conciseResult(model: ReturnType<typeof buildToolCallModel>): string {
  if (model.error) {
    return model.error
  }
  if (model.blocked) {
    const reason = readString(model.result, ['block_reason'])
    return `安全护栏已拦截该请求，未产生真实出站流量${reason ? `（${blockReasonLabel(reason)}）` : ''}。`
  }
  const excerpt = readString(model.result, ['body_excerpt', 'summary', 'body'])
  if (excerpt) {
    return excerpt.length > 400 ? `${excerpt.slice(0, 400)}…` : excerpt
  }
  if (model.statusCode !== null) {
    return `HTTP ${model.statusCode}`
  }
  return model.success ? '执行完成，未返回摘要。' : '未获得有效响应。'
}

export function ToolCallCard({
  checkpoint,
  traffic,
  selected = false,
  branchName,
  onInspect,
  onSelectCheckpoint,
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
  const roleKey = checkpointRole(checkpoint) === 'verifier' ? 'verifier' : 'executor'
  const roleMeta = ROLE_META[roleKey]
  const branchSuffix = branchName && branchName !== 'main' ? `探索路径：${branchName}` : '主路径'
  const rowTitle = `发起角色：${roleMeta.label} · ${branchSuffix}\n${model.argsSummary}`

  return (
    <div
      data-testid="tool-call-card"
      data-selected={selected ? 'true' : 'false'}
      className={cn(
        'group rounded-lg py-1.5 pr-1 transition-colors duration-150',
        selected && 'bg-slate-50',
      )}
    >
      <div className="flex items-center gap-0.5">
        <button
          type="button"
          aria-expanded={expanded}
          aria-label={`${expanded ? '收起' : '展开'}工具调用 ${model.toolName}`}
          title={rowTitle}
          onClick={() => setExpanded((value) => !value)}
          className="flex min-w-0 flex-1 items-center gap-1.5 rounded-lg py-0.5 text-left transition-colors duration-150"
        >
          <ChevronRight
            className={cn(
              'size-3.5 shrink-0 text-slate-500 transition-transform duration-150',
              expanded && 'rotate-90',
            )}
            aria-hidden="true"
          />
          <Terminal className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
          <span className="shrink-0 text-[13px] font-medium text-slate-900">
            {model.toolName}
          </span>
          <span className="min-w-0 flex-1 truncate text-[13px] text-slate-700">
            {model.argsSummary}
          </span>
        </button>
        <span className="shrink-0 text-[12px] text-slate-600 tabular-nums">
          {model.durationMs !== null ? formatDuration(model.durationMs) : '—'}
        </span>
        {model.statusCode !== null && !model.blocked ? (
          <span
            className={cn(
              'shrink-0 pl-1 text-[12px] tabular-nums',
              model.statusCode >= 500
                ? 'text-red-500'
                : model.statusCode >= 400
                  ? 'text-amber-600'
                  : 'text-slate-600',
            )}
          >
            {model.statusCode}
          </span>
        ) : null}
        <span role="img" aria-label={statusLabel} title={statusLabel} className="shrink-0 pl-0.5">
          {model.success ? (
            <CheckCircle2 className="size-3.5 text-emerald-500" aria-hidden="true" />
          ) : (
            <XCircle className="size-3.5 text-red-500" aria-hidden="true" />
          )}
        </span>
        <button
          type="button"
          aria-label={`查看节点详情 ${model.toolName}`}
          title="在右侧查看节点详情"
          onClick={() => onSelectCheckpoint?.(checkpoint.id)}
          className={ACTION_BUTTON}
        >
          <PanelRightOpen className="size-3.5" aria-hidden="true" />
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
        <div
          data-testid="tool-call-result"
          className={cn(
            'conversation-summary-card mt-1.5 ml-5 flex flex-col gap-1.5 rounded-lg px-3 py-2 text-[13px] leading-relaxed text-slate-700',
            summaryCardClass(),
          )}
        >
          <p className="flex flex-wrap items-center gap-1.5 text-[12px] text-slate-600">
            <span>{roleMeta.label}</span>
            <span aria-hidden="true">·</span>
            <span className="font-mono text-[11px]">{branchName ?? 'main'}</span>
          </p>
          {model.error ? <Notice tone="danger">{model.error}</Notice> : null}
          {model.blocked ? (
            <Notice tone="warn">安全护栏已拦截该请求，未产生真实出站流量。</Notice>
          ) : null}
          <p className="break-all">
            <span className="font-semibold text-slate-900">请求：</span>
            <span className="font-mono text-[12px]">{model.argsSummary}</span>
          </p>
          <p className="break-words whitespace-pre-wrap">
            <span className="font-semibold text-slate-900">结果：</span>
            {conciseResult(model)}
          </p>
        </div>
      ) : null}
    </div>
  )
}
