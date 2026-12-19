import type { CheckpointOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { ShortId } from '@/components/ui/ShortId'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { nodeTypeLabel } from '@/features/workbench/graph/buildGraph'
import { formatDateTime } from '@/lib/format'
import { branchLabel } from '@/lib/labels'

function readSummary(snapshot: Record<string, unknown>): string | null {
  const value = snapshot.working_memory_summary
  return typeof value === 'string' && value.trim() ? value : null
}

function readGoals(snapshot: Record<string, unknown>): string[] {
  const value = snapshot.active_goals
  if (!Array.isArray(value)) {
    return []
  }
  return value.filter((item): item is string => typeof item === 'string' && item.trim() !== '')
}

export function ThoughtChainTab({ checkpoint }: { checkpoint: CheckpointOut }) {
  const summary = readSummary(checkpoint.state_snapshot)
  const goals = readGoals(checkpoint.state_snapshot)

  return (
    <div className="flex flex-col gap-4 p-3">
      <section>
        <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle">节点信息</h3>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <Badge tone="accent">{nodeTypeLabel(checkpoint.node_type)}</Badge>
          <Badge tone={checkpoint.branch_name === 'main' ? 'neutral' : 'accent'}>
            {branchLabel(checkpoint.branch_name)}
          </Badge>
          <span className="inline-flex items-center gap-1 font-mono text-[13px] text-ink-subtle">
            <ShortId id={checkpoint.id} label="节点 ID" />
            <span>· {formatDateTime(checkpoint.created_at)}</span>
          </span>
        </div>
      </section>

      <section>
        <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">
          推理摘要
        </h3>
        <div className="mt-2 rounded-md border border-line bg-canvas p-3">
          <SanitizedMarkdown markdown={summary} emptyText="该检查点没有记录推理摘要。" />
        </div>
      </section>

      {goals.length > 0 ? (
        <section>
          <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">
            当前目标
          </h3>
          <ul className="mt-2 flex list-disc flex-col gap-1 pl-4 text-xs leading-relaxed text-ink-muted">
            {goals.map((goal, index) => (
              <li key={`${index}-${goal}`}>{goal}</li>
            ))}
          </ul>
        </section>
      ) : null}

      <section>
        <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">
          节点数据
        </h3>
        <div className="mt-2">
          <JsonBlock value={checkpoint.payload} copyable maxHeightClass="max-h-64" />
        </div>
      </section>

      <section>
        <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">
          状态快照
        </h3>
        <div className="mt-2">
          <JsonBlock value={checkpoint.state_snapshot} copyable maxHeightClass="max-h-56" />
        </div>
      </section>
    </div>
  )
}
