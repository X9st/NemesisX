import { useEffect, useMemo, useRef } from 'react'
import { Bot, ShieldAlert, Sparkles, UserRound } from 'lucide-react'

import type { CheckpointOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { cn } from '@/components/ui/cn'
import { ToolCallCard } from '@/features/workbench/components/ToolCallCard'
import {
  humanInstructionFor,
  readRecord,
  readString,
  reasoningMarkdownFor,
} from '@/features/workbench/conversationUtils'
import { sortCheckpoints, severityText } from '@/features/workbench/workbenchUtils'
import { severityTone } from '@/lib/findingStatus'
import { formatTime } from '@/lib/format'
import { branchLabel } from '@/lib/labels'
import type { TrafficEntry } from '@/stores/eventStore'

interface ConversationStreamProps {
  checkpoints: readonly CheckpointOut[]
  selectedId: string | null
  traffic: readonly TrafficEntry[]
  pendingInstruction?: string | null
  onSelectCheckpoint: (checkpointId: string) => void
  onInspect: (checkpoint: CheckpointOut, tab: 'traffic' | 'source') => void
}

function roleLabelFor(checkpoint: CheckpointOut): string {
  switch (checkpoint.node_type) {
    case 'SAST_HYPOTHESIS':
      return '规划引擎 · 源码线索'
    case 'COMPACTION':
      return '上下文整理'
    case 'FINDING_DISCOVERY':
      return '漏洞验证'
    case 'HUMAN_INTERVENTION':
      return '你'
    default:
      return '规划引擎 · 推理'
  }
}

export function ConversationStream({
  checkpoints,
  selectedId,
  traffic,
  pendingInstruction = null,
  onSelectCheckpoint,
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

  if (ordered.length === 0 && !pendingInstruction) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <p className="max-w-md rounded-md border border-dashed border-line-strong bg-panel px-4 py-3 text-center text-xs leading-relaxed text-ink-subtle">
          暂无对话记录。启动任务后，AI 的推理过程、工具调用与人工指令会按时间顺序出现在这里。
        </p>
      </div>
    )
  }

  const registerRef = (id: string) => (element: HTMLDivElement | null) => {
    if (element) {
      itemRefs.current.set(id, element)
    } else {
      itemRefs.current.delete(id)
    }
  }

  return (
    <div className="h-full overflow-y-auto" data-testid="conversation-stream">
      <div className="mx-auto flex max-w-4xl flex-col gap-3 px-4 py-4">
        {ordered.map((checkpoint) => {
          const selected = checkpoint.id === selectedId
          const branchBadge =
            checkpoint.branch_name !== 'main' ? (
              <Badge tone="accent" className="px-1.5 py-0 text-[12px]">
                {branchLabel(checkpoint.branch_name)}
              </Badge>
            ) : null

          if (checkpoint.node_type === 'HUMAN_INTERVENTION') {
            return (
              <div
                key={checkpoint.id}
                ref={registerRef(checkpoint.id)}
                data-testid="conversation-item"
                data-node-type="HUMAN_INTERVENTION"
                className="flex flex-col items-end gap-1"
              >
                <div className="flex items-center gap-1.5 text-[12px] text-ink-subtle">
                  {branchBadge}
                  <span>人工指令</span>
                  <span className="font-mono">{formatTime(checkpoint.created_at)}</span>
                </div>
                <button
                  type="button"
                  onClick={() => onSelectCheckpoint(checkpoint.id)}
                  className={cn(
                    'max-w-[88%] rounded-lg rounded-tr-sm border px-3 py-2 text-left text-[13px] leading-relaxed break-words whitespace-pre-wrap text-ink transition-colors duration-150',
                    selected
                      ? 'border-accent/70 bg-accent-soft'
                      : 'border-accent/35 bg-accent-soft/60 hover:border-accent/55',
                  )}
                >
                  <span className="mb-1 flex items-center gap-1.5 text-[12px] font-medium text-accent">
                    <UserRound className="size-3" aria-hidden="true" />
                    我的指令
                  </span>
                  {humanInstructionFor(checkpoint)}
                </button>
              </div>
            )
          }

          if (checkpoint.node_type === 'TOOL_CALL') {
            return (
              <div
                key={checkpoint.id}
                ref={registerRef(checkpoint.id)}
                data-testid="conversation-item"
                data-node-type="TOOL_CALL"
                className="flex gap-2.5"
                onClick={() => onSelectCheckpoint(checkpoint.id)}
              >
                <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-line bg-panel text-ink-muted">
                  <Bot className="size-3.5" aria-hidden="true" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="mb-1 flex items-center gap-1.5 text-[12px] text-ink-subtle">
                    <span className="font-medium text-ink-muted">工具调用</span>
                    <span className="font-mono">{formatTime(checkpoint.created_at)}</span>
                    {branchBadge}
                  </div>
                  <ToolCallCard
                    checkpoint={checkpoint}
                    traffic={traffic}
                    selected={selected}
                    onInspect={(tab) => onInspect(checkpoint, tab)}
                  />
                </div>
              </div>
            )
          }

          if (checkpoint.node_type === 'FINDING_DISCOVERY') {
            const payload = readRecord(checkpoint.payload)
            const severity = readString(payload, ['severity']) ?? 'INFO'
            const title =
              readString(payload, ['title', 'summary']) ?? '发现疑似漏洞'
            return (
              <div
                key={checkpoint.id}
                ref={registerRef(checkpoint.id)}
                data-testid="conversation-item"
                data-node-type="FINDING_DISCOVERY"
                className="flex gap-2.5"
              >
                <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-danger/30 bg-danger/10 text-danger">
                  <ShieldAlert className="size-3.5" aria-hidden="true" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="mb-1 flex items-center gap-1.5 text-[12px] text-ink-subtle">
                    <span className="font-medium text-ink-muted">漏洞发现</span>
                    <span className="font-mono">{formatTime(checkpoint.created_at)}</span>
                    {branchBadge}
                  </div>
                  <button
                    type="button"
                    onClick={() => onSelectCheckpoint(checkpoint.id)}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-lg border bg-panel px-3 py-2 text-left transition-colors duration-150',
                      selected
                        ? 'border-accent/60 bg-accent-soft/40'
                        : 'border-line hover:border-line-strong hover:bg-panel-raised',
                    )}
                  >
                    <ShieldAlert className="size-4 shrink-0 text-danger" aria-hidden="true" />
                    <Badge
                      tone={severityTone(severity)}
                      className="shrink-0 px-1.5 py-0 text-[12px]"
                    >
                      {severityText(severity)}
                    </Badge>
                    <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">
                      {title}
                    </span>
                  </button>
                </div>
              </div>
            )
          }

          const markdown = reasoningMarkdownFor(checkpoint)
          return (
            <div
              key={checkpoint.id}
              ref={registerRef(checkpoint.id)}
              data-testid="conversation-item"
              data-node-type={checkpoint.node_type}
              className={cn(
                'flex gap-2.5 rounded-lg border px-3 py-2.5 transition-colors duration-150',
                selected
                  ? 'border-accent/50 bg-accent-soft/25'
                  : 'border-transparent hover:bg-panel-raised/60',
              )}
            >
              <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-line bg-panel text-accent">
                {checkpoint.node_type === 'COMPACTION' ? (
                  <Sparkles className="size-3.5" aria-hidden="true" />
                ) : (
                  <Bot className="size-3.5" aria-hidden="true" />
                )}
              </span>
              <div className="min-w-0 flex-1">
                <button
                  type="button"
                  onClick={() => onSelectCheckpoint(checkpoint.id)}
                  className="mb-1 flex w-full items-center gap-1.5 text-left text-[12px] text-ink-subtle transition-colors hover:text-ink"
                >
                  <span className="font-medium text-ink-muted">
                    {roleLabelFor(checkpoint)}
                  </span>
                  <span className="font-mono">{formatTime(checkpoint.created_at)}</span>
                  {branchBadge}
                </button>
                <SanitizedMarkdown
                  markdown={markdown}
                  emptyText="该节点没有记录推理摘要。"
                  className="text-[13px]"
                />
              </div>
            </div>
          )
        })}

        {pendingInstruction ? (
          <div
            data-testid="pending-instruction"
            className="flex flex-col items-end gap-1"
          >
            <div className="flex items-center gap-1.5 text-[12px] text-ink-subtle">
              <span>人工指令 · 发送中</span>
            </div>
            <div className="max-w-[88%] rounded-lg rounded-tr-sm border border-accent/35 bg-accent-soft/60 px-3 py-2 text-[13px] leading-relaxed break-words whitespace-pre-wrap text-ink">
              {pendingInstruction}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}
