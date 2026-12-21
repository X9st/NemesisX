import { useEffect, useState, type ReactNode } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'

import type { CheckpointOut } from '@/api/types'
import { Badge, type Tone } from '@/components/ui/Badge'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { ShortId } from '@/components/ui/ShortId'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import {
  buildToolCallModel,
  readString,
  type ToolCallModel,
} from '@/features/workbench/conversationUtils'
import { nodeTypeLabel } from '@/features/workbench/graph/buildGraph'
import { formatDateTime, formatDuration } from '@/lib/format'
import { blockReasonLabel, branchLabel } from '@/lib/labels'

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

export function actionLabelFor(toolName: string): string {
  if (toolName === 'replay_http') {
    return 'HTTP 请求'
  }
  if (toolName === 'execute_playbook') {
    return '执行复测脚本'
  }
  if (toolName === 'execute_tool') {
    return '沙箱工具执行'
  }
  if (toolName === 'search_assets') {
    return '资产检索'
  }
  if (toolName === 'memory_search') {
    return '经验记忆检索'
  }
  if (toolName.startsWith('mcp.')) {
    return 'MCP 工具调用'
  }
  if (toolName.startsWith('custom.')) {
    return '自定义沙箱工具执行'
  }
  return toolName || '工具调用'
}

function toolTargetText(model: ToolCallModel): string {
  const method = readString(model.args, ['method'])
  const url = readString(model.args, ['url', 'path'])
  if (method && url) {
    return `${method} ${url}`
  }
  if (url) {
    return url
  }
  return model.argsSummary && model.argsSummary !== '—' ? model.argsSummary : '—'
}

function toolStatus(model: ToolCallModel): { text: string; tone: Tone } {
  if (model.blocked) {
    const reason = readString(model.result, ['block_reason'])
    return {
      text: reason ? `已被安全护栏拦截 · ${blockReasonLabel(reason)}` : '已被安全护栏拦截',
      tone: 'danger',
    }
  }
  if (model.statusCode !== null && model.statusCode > 0) {
    const tone: Tone =
      model.statusCode >= 500
        ? 'danger'
        : model.statusCode >= 400
          ? 'warn'
          : model.statusCode >= 200 && model.statusCode < 300
            ? 'ok'
            : 'neutral'
    return { text: String(model.statusCode), tone }
  }
  if (model.error) {
    return { text: '执行失败', tone: 'danger' }
  }
  return { text: '无响应', tone: model.success ? 'neutral' : 'danger' }
}

function toolResultSummary(model: ToolCallModel): string {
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
  return model.success ? '执行完成，未返回摘要。' : '未获得有效响应，可展开底部「查看原始技术数据」排查。'
}

interface InfoRowProps {
  label: string
  children: ReactNode
}

function InfoRow({ label, children }: InfoRowProps) {
  return (
    <>
      <dt className="text-ink-subtle">{label}</dt>
      <dd className="min-w-0 text-ink">{children}</dd>
    </>
  )
}

export function ThoughtChainTab({ checkpoint }: { checkpoint: CheckpointOut }) {
  const [rawOpen, setRawOpen] = useState(false)
  const summary = readSummary(checkpoint.state_snapshot)
  const goals = readGoals(checkpoint.state_snapshot)

  useEffect(() => {
    setRawOpen(false)
  }, [checkpoint.id])

  const isTool = checkpoint.node_type === 'TOOL_CALL'
  const model = isTool ? buildToolCallModel(checkpoint, []) : null
  const status = model ? toolStatus(model) : null

  return (
    <div className="flex flex-col gap-4 p-3">
      <section>
        <h3 className="text-[13px] font-semibold text-ink-subtle">节点信息</h3>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <Badge tone="accent">{nodeTypeLabel(checkpoint.node_type)}</Badge>
          <Badge tone={checkpoint.branch_name === 'main' ? 'neutral' : 'accent'}>
            {branchLabel(checkpoint.branch_name)}
          </Badge>
          <span className="inline-flex items-center gap-1 font-mono text-[12px] text-ink-subtle">
            <ShortId id={checkpoint.id} label="节点 ID" />
            <span>· {formatDateTime(checkpoint.created_at)}</span>
          </span>
        </div>
      </section>

      {model && status ? (
        <section>
          <h3 className="text-[13px] font-semibold text-ink-subtle">执行结果</h3>
          <dl className="mt-2 grid grid-cols-[84px_minmax(0,1fr)] gap-x-3 gap-y-2.5 rounded-lg border border-line bg-canvas p-3 text-[13px] leading-relaxed">
            <InfoRow label="执行动作">
              <span className="font-medium">{actionLabelFor(model.toolName)}</span>
              <span className="ml-1.5 font-mono text-[12px] text-ink-subtle">
                {model.toolName}
              </span>
            </InfoRow>
            <InfoRow label="目标地址">
              <span className="break-all">{toolTargetText(model)}</span>
            </InfoRow>
            <InfoRow label="响应状态">
              <span className="flex flex-wrap items-center gap-2">
                <Badge tone={status.tone}>{status.text}</Badge>
                <span className="font-mono text-[12px] text-ink-subtle">
                  耗时 {model.durationMs !== null ? formatDuration(model.durationMs) : '—'}
                </span>
              </span>
            </InfoRow>
            <InfoRow label={model.success ? '结果摘要' : '失败原因'}>
              <span className="block max-h-28 overflow-y-auto break-words whitespace-pre-wrap text-ink-muted">
                {toolResultSummary(model)}
              </span>
            </InfoRow>
          </dl>
        </section>
      ) : null}

      <section>
        <h3 className="text-[13px] font-semibold text-ink-subtle">推理摘要</h3>
        <div className="mt-2 rounded-md border border-line bg-canvas p-3">
          <SanitizedMarkdown markdown={summary} emptyText="该检查点没有记录推理摘要。" />
        </div>
      </section>

      {goals.length > 0 ? (
        <section>
          <h3 className="text-[13px] font-semibold text-ink-subtle">当前目标</h3>
          <ul className="mt-2 flex list-disc flex-col gap-1 pl-4 text-xs leading-relaxed text-ink-muted">
            {goals.map((goal, index) => (
              <li key={`${index}-${goal}`}>{goal}</li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="border-t border-line pt-3">
        <button
          type="button"
          aria-expanded={rawOpen}
          onClick={() => setRawOpen((value) => !value)}
          className="flex items-center gap-1.5 text-[13px] font-medium text-ink-subtle transition-colors duration-150 hover:text-ink"
        >
          {rawOpen ? (
            <ChevronDown className="size-3.5 shrink-0" aria-hidden="true" />
          ) : (
            <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />
          )}
          查看原始技术数据
        </button>
        {rawOpen ? (
          <div className="mt-2">
            <JsonBlock
              value={{
                payload: checkpoint.payload,
                state_snapshot: checkpoint.state_snapshot,
              }}
              copyable
              maxHeightClass="max-h-72"
            />
          </div>
        ) : null}
      </section>
    </div>
  )
}
