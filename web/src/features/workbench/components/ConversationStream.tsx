import { useEffect, useMemo, useRef, useState } from 'react'
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  GitBranch,
  PanelRightOpen,
  Paperclip,
  ShieldAlert,
  Sparkles,
  UserRound,
  XCircle,
} from 'lucide-react'

import type { CheckpointOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { TokenUsage } from '@/components/ui/TokenUsage'
import { cn } from '@/components/ui/cn'
import { ToolCallCard } from '@/features/workbench/components/ToolCallCard'
import {
  attachmentsFor,
  humanInstructionFor,
  readRecord,
  readString,
  reasoningMarkdownFor,
} from '@/features/workbench/conversationUtils'
import { roleMetaForCheckpoint } from '@/features/workbench/roleStyles'
import { summaryCardClass } from '@/features/workbench/summaryStyles'
import { sortCheckpoints, severityText } from '@/features/workbench/workbenchUtils'
import { severityTone } from '@/lib/findingStatus'
import { formatBytes, formatDuration, formatTime } from '@/lib/format'
import { branchLabel } from '@/lib/labels'
import type { TrafficEntry } from '@/stores/eventStore'

interface ConversationStreamProps {
  checkpoints: readonly CheckpointOut[]
  selectedId: string | null
  traffic: readonly TrafficEntry[]
  pendingInstruction?: string | null
  sessionName?: string
  branchName?: string
  modelLabel?: string
  tokenUsage?: Record<string, unknown> | null
  onSelectCheckpoint: (checkpointId: string) => void
  onOpenFinding?: (checkpoint: CheckpointOut) => void
  onInspect: (checkpoint: CheckpointOut, tab: 'traffic' | 'source') => void
}

function roleLabelFor(checkpoint: CheckpointOut): string {
  return roleMetaForCheckpoint(checkpoint).label
}

function isSummaryCheckpoint(checkpoint: CheckpointOut): boolean {
  if (
    checkpoint.node_type === 'COMPACTION' ||
    checkpoint.node_type === 'HUMAN_INTERVENTION' ||
    checkpoint.node_type === 'FINDING_DISCOVERY' ||
    checkpoint.node_type === 'SAST_HYPOTHESIS'
  ) {
    return true
  }
  return checkpoint.node_type === 'PLAN' && checkpoint.payload.finalized === true
}

function oneLineSummary(markdown: string | null, fallback: string): string {
  if (!markdown) {
    return fallback
  }
  const plain = markdown
    .replace(/[#>*_`~()[\]\-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  if (!plain) {
    return fallback
  }
  return plain.length > 90 ? `${plain.slice(0, 90)}…` : plain
}

interface ThoughtProcessRowProps {
  checkpoint: CheckpointOut
  selected: boolean
  onSelectCheckpoint: (checkpointId: string) => void
}

function ThoughtProcessRow({
  checkpoint,
  selected,
  onSelectCheckpoint,
}: ThoughtProcessRowProps) {
  const [expanded, setExpanded] = useState(false)
  const summary = reasoningMarkdownFor(checkpoint)
  const label = roleLabelFor(checkpoint)
  const line = oneLineSummary(summary, label)
  const payload = readRecord(checkpoint.payload) ?? {}
  const failed = Boolean(
    payload.stalled === true ||
      payload.cancelled === true ||
      readString(payload, ['error']),
  )

  return (
    <div
      data-testid="thought-process-row"
      className="group rounded-lg py-1.5 pr-1 transition-colors duration-150"
    >
      <div className="flex items-center gap-0.5">
        <button
          type="button"
          aria-expanded={expanded}
          aria-label={`${expanded ? '收起' : '展开'}思考过程 ${line}`}
          title={`发起角色：${label}\n${line}`}
          onClick={() => setExpanded((value) => !value)}
          className="flex min-w-0 flex-1 items-center gap-1.5 rounded-lg py-0.5 text-left transition-colors duration-150"
        >
          {expanded ? (
            <ChevronDown className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
          ) : (
            <ChevronRight className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
          )}
          <Sparkles className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
          <span className="shrink-0 text-[12px] text-slate-600">{label}</span>
          <span className="min-w-0 flex-1 truncate text-[13px] text-slate-800">{line}</span>
        </button>
        <span className="shrink-0 text-[12px] text-slate-600 tabular-nums">
          {formatTime(checkpoint.created_at)}
        </span>
        <span
          role="img"
          aria-label={failed ? '思考中断' : '思考完成'}
          title={failed ? '思考中断' : '思考完成'}
          className="shrink-0 pl-0.5"
        >
          {failed ? (
            <XCircle className="size-3.5 text-red-500" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="size-3.5 text-emerald-500" aria-hidden="true" />
          )}
        </span>
        <button
          type="button"
          aria-label={`查看节点详情 ${label}`}
          title="在右侧查看节点详情"
          onClick={() => onSelectCheckpoint(checkpoint.id)}
          className={cn(
            'flex size-6 shrink-0 items-center justify-center rounded-md text-slate-500 opacity-0 transition-opacity duration-150 hover:bg-slate-100 hover:text-slate-900 focus-visible:opacity-100 group-hover:opacity-100',
            selected && 'text-slate-700 opacity-100',
          )}
        >
          <PanelRightOpen className="size-3.5" aria-hidden="true" />
        </button>
      </div>
      {expanded ? (
        <div
          data-testid="thought-detail"
          className={cn(
            'conversation-summary-card mt-1.5 ml-5 rounded-lg px-3.5 py-2.5 text-sm leading-relaxed',
            summaryCardClass(),
          )}
        >
          <SanitizedMarkdown
            markdown={summary}
            emptyText="该节点没有记录推理摘要。"
            className="text-sm leading-relaxed"
          />
        </div>
      ) : null}
    </div>
  )
}

export function ConversationStream({
  checkpoints,
  selectedId,
  traffic,
  pendingInstruction = null,
  sessionName = '',
  branchName,
  modelLabel = '默认模型',
  tokenUsage = null,
  onSelectCheckpoint,
  onOpenFinding,
  onInspect,
}: ConversationStreamProps) {
  const ordered = useMemo(() => sortCheckpoints(checkpoints), [checkpoints])
  const itemRefs = useRef(new Map<string, HTMLDivElement>())

  useEffect(() => {
    if (!selectedId) {
      return
    }
    itemRefs.current.get(selectedId)?.scrollIntoView?.({
      block: 'center',
      behavior: 'smooth',
    })
  }, [selectedId, ordered.length])

  const activeBranch = branchName ?? ordered[ordered.length - 1]?.branch_name ?? 'main'
  const totalDurationMs = useMemo(() => {
    if (ordered.length < 2) {
      return null
    }
    const first = Date.parse(ordered[0].created_at)
    const last = Date.parse(ordered[ordered.length - 1].created_at)
    if (!Number.isFinite(first) || !Number.isFinite(last)) {
      return null
    }
    return Math.max(0, last - first)
  }, [ordered])

  const registerRef = (id: string) => (element: HTMLDivElement | null) => {
    if (element) {
      itemRefs.current.set(id, element)
    } else {
      itemRefs.current.delete(id)
    }
  }

  const summaryCardClasses = (selected: boolean): string =>
    cn(
      'conversation-summary-card rounded-lg px-4 py-3 text-sm leading-relaxed text-slate-800',
      summaryCardClass(),
      selected ? 'ring-1 ring-slate-200' : '',
    )

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="conversation-stream">
      <div
        data-testid="conversation-meta-bar"
        className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-b border-slate-200/70 px-4 py-2 text-[12px] text-slate-600"
      >
        <span className="inline-flex min-w-0 items-center gap-1.5">
          <GitBranch className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
          <span className="font-medium whitespace-nowrap text-slate-900">
            {branchLabel(activeBranch)}
          </span>
          {sessionName ? (
            <>
              <span aria-hidden="true">·</span>
              <span className="max-w-[28ch] truncate" title={sessionName}>
                {sessionName}
              </span>
            </>
          ) : null}
        </span>
        <span
          className="inline-flex shrink-0 items-center gap-1 rounded-md bg-slate-100 px-1.5 py-0.5 text-[12px] text-slate-700"
          title="当前使用模型"
        >
          <Cpu className="size-3" aria-hidden="true" />
          {modelLabel}
        </span>
        <span className="ml-auto flex shrink-0 items-center gap-2 text-[12px] tabular-nums whitespace-nowrap">
          <TokenUsage usage={tokenUsage} className="text-[12px]" />
          <span aria-hidden="true">·</span>
          <span>耗时 {totalDurationMs !== null ? formatDuration(totalDurationMs) : '—'}</span>
        </span>
      </div>

      {ordered.length === 0 && !pendingInstruction ? (
        <div className="flex min-h-0 flex-1 items-center justify-center p-6">
          <p className="max-w-md rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-3 text-center text-[13px] leading-relaxed text-slate-600">
            暂无对话记录。启动任务后，AI 的推理过程、工具调用与人工指令会按时间顺序出现在这里。
          </p>
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex w-full max-w-4xl flex-col gap-0.5 px-4 py-4">
            {ordered.map((checkpoint) => {
              const selected = checkpoint.id === selectedId
              const branchBadge =
                checkpoint.branch_name !== 'main' ? (
                  <span className="text-[12px] text-slate-600">
                    {branchLabel(checkpoint.branch_name)}
                  </span>
                ) : null

              if (checkpoint.node_type === 'TOOL_CALL') {
                return (
                  <div
                    key={checkpoint.id}
                    ref={registerRef(checkpoint.id)}
                    data-testid="conversation-item"
                    data-node-type="TOOL_CALL"
                  >
                    <ToolCallCard
                      checkpoint={checkpoint}
                      traffic={traffic}
                      selected={selected}
                      branchName={checkpoint.branch_name}
                      onSelectCheckpoint={onSelectCheckpoint}
                      onInspect={(tab) => onInspect(checkpoint, tab)}
                    />
                  </div>
                )
              }

              if (!isSummaryCheckpoint(checkpoint)) {
                return (
                  <div
                    key={checkpoint.id}
                    ref={registerRef(checkpoint.id)}
                    data-testid="conversation-item"
                    data-node-type={checkpoint.node_type}
                  >
                    <ThoughtProcessRow
                      checkpoint={checkpoint}
                      selected={selected}
                      onSelectCheckpoint={onSelectCheckpoint}
                    />
                  </div>
                )
              }

              if (checkpoint.node_type === 'HUMAN_INTERVENTION') {
                const attachments = attachmentsFor(checkpoint)
                return (
                  <div
                    key={checkpoint.id}
                    ref={registerRef(checkpoint.id)}
                    data-testid="conversation-item"
                    data-node-type="HUMAN_INTERVENTION"
                    className={summaryCardClasses(selected)}
                  >
                    <div className="mb-1.5 flex items-center gap-1.5 text-[12px] text-slate-600">
                      <UserRound className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
                      <span className="font-semibold text-slate-700">我的指令</span>
                      {branchBadge}
                      <span className="ml-auto tabular-nums">
                        {formatTime(checkpoint.created_at)}
                      </span>
                      <button
                        type="button"
                        aria-label="查看节点详情 人工指令"
                        title="在右侧查看节点详情"
                        onClick={() => onSelectCheckpoint(checkpoint.id)}
                        className="flex size-6 items-center justify-center rounded-md text-slate-500 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900"
                      >
                        <PanelRightOpen className="size-3.5" aria-hidden="true" />
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={() => onSelectCheckpoint(checkpoint.id)}
                      className="block w-full text-left text-[13px] leading-relaxed font-medium break-words whitespace-pre-wrap text-slate-900"
                    >
                      {humanInstructionFor(checkpoint)}
                    </button>
                    {attachments.length > 0 ? (
                      <ul aria-label="人工指令附件" className="mt-2 flex flex-col gap-1">
                        {attachments.map((attachment) => (
                          <li
                            key={attachment.id}
                            data-testid="intervention-attachment"
                            className="flex items-start gap-1.5 rounded-md border border-slate-200/80 bg-white/70 px-2 py-1.5 text-[12px] text-slate-700"
                          >
                            <Paperclip
                              className="mt-0.5 size-3 shrink-0 text-slate-500"
                              aria-hidden="true"
                            />
                            <span className="min-w-0 flex-1">
                              <span className="flex min-w-0 items-center gap-1.5">
                                <span
                                  className="min-w-0 truncate font-medium text-slate-800"
                                  title={attachment.filename}
                                >
                                  {attachment.filename}
                                </span>
                                {attachment.sizeBytes !== null ? (
                                  <span className="shrink-0 text-slate-500 tabular-nums">
                                    {formatBytes(attachment.sizeBytes)}
                                  </span>
                                ) : null}
                                <span className="shrink-0 rounded bg-slate-200/60 px-1 py-0 text-[12px] text-slate-600">
                                  已注入上下文
                                </span>
                              </span>
                              {attachment.textExcerpt ? (
                                <span
                                  className="mt-0.5 block truncate text-[12px] text-slate-500"
                                  title={attachment.textExcerpt}
                                >
                                  {attachment.textExcerpt}
                                </span>
                              ) : null}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                )
              }

              if (checkpoint.node_type === 'FINDING_DISCOVERY') {
                const payload = readRecord(checkpoint.payload)
                const severity = readString(payload, ['severity']) ?? 'INFO'
                const title = readString(payload, ['title', 'summary']) ?? '发现疑似漏洞'
                const openFinding = (): void => {
                  if (onOpenFinding) {
                    onOpenFinding(checkpoint)
                  } else {
                    onSelectCheckpoint(checkpoint.id)
                  }
                }
                return (
                  <div
                    key={checkpoint.id}
                    ref={registerRef(checkpoint.id)}
                    data-testid="conversation-item"
                    data-node-type="FINDING_DISCOVERY"
                    className={summaryCardClasses(selected)}
                  >
                    <div className="mb-1.5 flex items-center gap-1.5 text-[12px] text-slate-600">
                      <ShieldAlert className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
                      <span className="font-semibold text-slate-700">验证引擎 · 漏洞发现</span>
                      {branchBadge}
                      <span className="ml-auto tabular-nums">
                        {formatTime(checkpoint.created_at)}
                      </span>
                      <button
                        type="button"
                        aria-label="查看节点详情 漏洞发现"
                        title="查看漏洞报告"
                        onClick={openFinding}
                        className="flex size-6 items-center justify-center rounded-md text-slate-600 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900"
                      >
                        <PanelRightOpen className="size-3.5" aria-hidden="true" />
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={openFinding}
                      className="flex w-full items-center gap-2 text-left"
                    >
                      <Badge
                        tone={severityTone(severity)}
                        className="shrink-0 px-1.5 py-0 text-[12px]"
                      >
                        {severityText(severity)}
                      </Badge>
                      <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-slate-900">
                        {title}
                      </span>
                    </button>
                  </div>
                )
              }

              const markdown = reasoningMarkdownFor(checkpoint)
              const isFinal = checkpoint.payload.finalized === true
              return (
                <div
                  key={checkpoint.id}
                  ref={registerRef(checkpoint.id)}
                  data-testid="conversation-item"
                  data-node-type={checkpoint.node_type}
                  className={summaryCardClasses(selected)}
                >
                  <div className="mb-1.5 flex items-center gap-1.5 text-[12px] text-slate-600">
                    <Sparkles className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
                    <span className="text-[12px] text-slate-600">
                      {roleLabelFor(checkpoint)}
                    </span>
                    {isFinal ? (
                      <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[12px] font-medium text-slate-700">
                        最终结论
                      </span>
                    ) : checkpoint.node_type === 'COMPACTION' ? (
                      <span className="rounded bg-slate-200/50 px-1.5 py-0.5 text-[12px] font-medium text-slate-700">
                        阶段性总结
                      </span>
                    ) : null}
                    {branchBadge}
                    <span className="ml-auto tabular-nums">
                      {formatTime(checkpoint.created_at)}
                    </span>
                    <button
                      type="button"
                      aria-label={`查看节点详情 ${roleLabelFor(checkpoint)}`}
                      title="在右侧查看节点详情"
                      onClick={() => onSelectCheckpoint(checkpoint.id)}
                      className="flex size-6 items-center justify-center rounded-md text-slate-500 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900"
                    >
                      <PanelRightOpen className="size-3.5" aria-hidden="true" />
                    </button>
                  </div>
                  <SanitizedMarkdown
                    markdown={markdown}
                    emptyText="该节点没有记录推理摘要。"
                    className="text-sm leading-relaxed"
                  />
                </div>
              )
            })}

            {pendingInstruction ? (
              <div
                data-testid="pending-instruction"
                className={cn(
                  'conversation-summary-card rounded-lg px-4 py-3 text-sm leading-relaxed text-slate-800',
                  summaryCardClass(),
                )}
              >
                <div className="mb-1 flex items-center gap-1.5 text-[12px] text-slate-600">
                  <UserRound className="size-3.5 shrink-0 text-slate-500" aria-hidden="true" />
                  <span className="font-semibold text-slate-700">人工指令 · 发送中</span>
                </div>
                <p className="font-medium break-words whitespace-pre-wrap text-slate-900">
                  {pendingInstruction}
                </p>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  )
}
