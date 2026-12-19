import { useMemo } from 'react'

import type { CheckpointOut } from '@/api/types'
import { Badge, type Tone } from '@/components/ui/Badge'
import { cn } from '@/components/ui/cn'
import {
  describeCheckpoint,
  nodeKindFor,
  nodeTypeLabel,
  type NodeTone,
} from '@/features/workbench/graph/buildGraph'
import { formatTime } from '@/lib/format'
import { branchLabel } from '@/lib/labels'

const NODE_TYPE_TONE: Record<string, Tone> = {
  PLAN: 'neutral',
  TOOL_CALL: 'accent',
  SAST_HYPOTHESIS: 'accent',
  COMPACTION: 'neutral',
  HUMAN_INTERVENTION: 'warn',
  FINDING_DISCOVERY: 'danger',
}

function toneToBadgeTone(tone: NodeTone): Tone {
  return tone === 'neutral' ? 'neutral' : tone
}

interface TimelineViewProps {
  checkpoints: readonly CheckpointOut[]
  selectedId: string | null
  onSelect: (checkpointId: string) => void
}

export function TimelineView({ checkpoints, selectedId, onSelect }: TimelineViewProps) {
  const ordered = useMemo(
    () => [...checkpoints].sort((a, b) => a.created_at.localeCompare(b.created_at)),
    [checkpoints],
  )

  if (ordered.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <p className="rounded-md border border-dashed border-line-strong bg-panel px-4 py-3 text-xs text-ink-subtle">
          暂无检查点。启动任务后，时间线会按时间顺序列出每一步推理。
        </p>
      </div>
    )
  }

  return (
    <div className="h-full overflow-y-auto">
      <ol className="divide-y divide-line">
        {ordered.map((checkpoint) => {
          const presentation = describeCheckpoint(checkpoint)
          const selected = checkpoint.id === selectedId
          const kind = nodeKindFor(checkpoint.node_type)
          return (
            <li key={checkpoint.id}>
              <button
                type="button"
                onClick={() => onSelect(checkpoint.id)}
                className={cn(
                  'flex w-full items-start gap-3 px-4 py-2.5 text-left transition-colors duration-150',
                  selected ? 'bg-accent-soft' : 'hover:bg-panel-raised',
                )}
              >
                <span className="mt-0.5 w-16 shrink-0 font-mono text-[13px] text-ink-subtle">
                  {formatTime(checkpoint.created_at)}
                </span>
                <Badge tone={NODE_TYPE_TONE[checkpoint.node_type] ?? 'neutral'} className="mt-0.5 shrink-0">
                  {nodeTypeLabel(checkpoint.node_type)}
                </Badge>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-xs font-medium text-ink">
                    {presentation.label}
                  </span>
                  {presentation.subtitle ? (
                    <span className="mt-0.5 block truncate font-mono text-[13px] text-ink-subtle">
                      {presentation.subtitle}
                    </span>
                  ) : null}
                </span>
                <span className="flex shrink-0 items-center gap-1.5">
                  {checkpoint.branch_name !== 'main' ? (
                    <Badge tone="accent">
                      {branchLabel(checkpoint.branch_name)}
                    </Badge>
                  ) : null}
                  {kind === 'tool' && presentation.statusCode !== null ? (
                    <Badge tone={toneToBadgeTone(presentation.tone)} mono>
                      {presentation.statusCode}
                    </Badge>
                  ) : null}
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
