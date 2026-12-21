import { useMemo } from 'react'
import { ArrowRight, Compass, ListTree, Sparkles } from 'lucide-react'

import type { CheckpointOut, ExplorationBranchOut } from '@/api/types'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { cn } from '@/components/ui/cn'
import {
  readRecord,
  readString,
  reasoningMarkdownFor,
} from '@/features/workbench/conversationUtils'
import { ROLE_META } from '@/features/workbench/roleStyles'
import { summaryCardClass } from '@/features/workbench/summaryStyles'
import {
  collectDiscoveredClues,
  sortCheckpoints,
  type DiscoveredClue,
} from '@/features/workbench/workbenchUtils'
import { formatTime } from '@/lib/format'

interface PlannerStreamProps {
  checkpoints: readonly CheckpointOut[]
  branches: readonly ExplorationBranchOut[]
  onSelectBranch: (branchName: string) => void
  onSelectCheckpoint?: (checkpointId: string) => void
}

const BRANCH_STATUS_LABEL: Record<string, string> = {
  PENDING: '待探索',
  RUNNING: '运行中',
  COMPLETED: '已完成',
  FAILED: '失败',
  PAUSED: '已暂停',
  CANCELLED: '已取消',
}

const CLUE_GROUPS: readonly { label: string; kinds: readonly string[] }[] = [
  { label: '前端 JS 资源', kinds: ['js'] },
  { label: 'API / 后台路径', kinds: ['api_base', 'api_path', 'path'] },
  { label: '表单 / 登录入口', kinds: ['form'] },
  { label: 'WebSocket', kinds: ['socket'] },
]

function ClueSection({ clues }: { clues: readonly DiscoveredClue[] }) {
  const grouped = CLUE_GROUPS.map((group) => ({
    label: group.label,
    items: clues.filter((clue) => group.kinds.includes(clue.kind)),
  })).filter((group) => group.items.length > 0)
  const knownKinds = new Set(CLUE_GROUPS.flatMap((group) => group.kinds))
  const others = clues.filter((clue) => !knownKinds.has(clue.kind))
  if (others.length > 0) {
    grouped.push({ label: '其他线索', items: others })
  }
  return (
    <section
      aria-label="攻击面线索汇总"
      data-testid="planner-clues"
      className="rounded-lg border border-slate-200/80 bg-slate-50/60 px-3.5 py-3"
    >
      <div className="flex items-center gap-1.5 text-[12px] text-slate-600">
        <Compass className="size-3.5 text-slate-500" aria-hidden="true" />
        <span className="font-semibold text-slate-900">已提取攻击面线索</span>
        <span className="ml-auto tabular-nums">{clues.length}</span>
      </div>
      {clues.length === 0 ? (
        <p className="mt-2 text-[13px] text-slate-600">暂未提取到攻击面线索。</p>
      ) : (
        <div className="mt-2 flex flex-col gap-2">
          {grouped.map((group) => (
            <div key={group.label} className="flex flex-col gap-1">
              <span className="text-[12px] font-medium text-slate-600">{group.label}</span>
              <div className="flex flex-wrap gap-1.5">
                {group.items.map((item) => (
                  <span
                    key={`${item.kind}:${item.value}`}
                    title={`${item.kind}: ${item.value}`}
                    className="max-w-full truncate rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[12px] text-slate-800"
                  >
                    {item.value}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

export function PlannerStream({
  checkpoints,
  branches,
  onSelectBranch,
  onSelectCheckpoint,
}: PlannerStreamProps) {
  const clues = useMemo(() => collectDiscoveredClues(checkpoints), [checkpoints])
  const plannerNodes = useMemo(
    () =>
      sortCheckpoints(
        checkpoints.filter(
          (item) =>
            item.branch_name === 'main' &&
            (item.node_type === 'PLAN' || item.node_type === 'COMPACTION'),
        ),
      ),
    [checkpoints],
  )
  const branchByTitle = useMemo(() => {
    const map = new Map<string, ExplorationBranchOut>()
    for (const branch of branches) {
      map.set(branch.title, branch)
    }
    return map
  }, [branches])

  const meta = ROLE_META.planner
  const compactorMeta = ROLE_META.compactor

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="planner-stream">
      <div className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-b border-slate-200/70 px-4 py-2 text-[12px] text-slate-600">
        <span className="inline-flex items-center gap-1 font-medium text-slate-700">
          <Sparkles className="size-3 text-slate-500" aria-hidden="true" />
          {meta.label}
        </span>
        <span className="text-slate-600">全局研判</span>
        <span className="ml-auto tabular-nums">{plannerNodes.length} 条规划记录</span>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-3 px-4 py-4">
          <ClueSection clues={clues} />

          <section aria-label="规划引擎记录流" className="flex flex-col gap-2.5">
            {plannerNodes.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3.5 py-3 text-[13px] text-slate-600">
                暂无规划引擎记录。任务启动后，全局研判、线索汇总与分支派发决策会展示在这里。
              </p>
            ) : (
              plannerNodes.map((checkpoint) => {
                const payload = readRecord(checkpoint.payload) ?? {}
                const decision = readRecord(payload.decision) ?? {}
                const isCompaction = checkpoint.node_type === 'COMPACTION'
                const isRejected = payload.finalize_rejected === true
                const isFinal = payload.finalized === true
                const dispatchedRaw = payload.dispatched_branches
                const dispatchedTitles = Array.isArray(dispatchedRaw)
                  ? dispatchedRaw.filter((item): item is string => typeof item === 'string')
                  : []
                const decisionBranches = Array.isArray(decision.branches)
                  ? decision.branches
                      .map((item) => readRecord(item))
                      .filter((item): item is Record<string, unknown> => item !== null)
                  : []
                const markdown = reasoningMarkdownFor(checkpoint)
                const decisionReason = readString(decision, ['summary'])
                const summary =
                  readString(payload, ['summary']) ??
                  decisionReason ??
                  markdown
                const title = isCompaction
                  ? '上下文整理 · 阶段摘要'
                  : isRejected
                    ? '规划引擎 · 自检拦截'
                    : dispatchedTitles.length > 0
                      ? '规划引擎 · 派发探索方向'
                      : isFinal
                        ? '规划引擎 · 最终结论'
                        : '规划引擎 · 全局态势分析'
                return (
                  <article
                    key={checkpoint.id}
                    data-testid="planner-record"
                    data-record-kind={
                      isCompaction
                        ? 'compaction'
                        : isRejected
                          ? 'rejected'
                          : dispatchedTitles.length > 0
                            ? 'dispatch'
                            : isFinal
                              ? 'final'
                              : 'analysis'
                    }
                    className={cn(
                      'conversation-summary-card rounded-lg px-4 py-3 text-sm leading-relaxed text-slate-800',
                      summaryCardClass(),
                    )}
                  >
                    <div className="mb-1.5 flex items-center gap-1.5 text-[12px] text-slate-600">
                      <span className="inline-flex items-center gap-1 text-[12px] font-medium text-slate-700">
                        {isCompaction ? compactorMeta.label : meta.label}
                      </span>
                      <span className="font-semibold text-slate-900">{title}</span>
                      {isFinal && !isRejected ? (
                        <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[12px] font-medium text-slate-700">
                          最终结论
                        </span>
                      ) : null}
                      <span className="ml-auto tabular-nums">{formatTime(checkpoint.created_at)}</span>
                      {onSelectCheckpoint ? (
                        <button
                          type="button"
                          aria-label={`查看节点详情 ${title}`}
                          title="在右侧查看节点详情"
                          onClick={() => onSelectCheckpoint(checkpoint.id)}
                          className="rounded px-1 text-slate-600 transition-colors duration-150 hover:text-slate-900"
                        >
                          详情
                        </button>
                      ) : null}
                    </div>

                    {isRejected ? (
                      <p className="text-[13px] leading-relaxed text-amber-700">
                        规划引擎尝试提前结束任务，被编排器自检拦截：要求先确认已覆盖已发现的 JS 与 API
                        端点，再决定是否结束。
                      </p>
                    ) : null}

                    {summary ? (
                      <SanitizedMarkdown
                        markdown={summary}
                        emptyText="该规划节点没有记录摘要。"
                        className="text-sm leading-relaxed"
                      />
                    ) : null}

                    {decisionReason && decisionReason !== summary ? (
                      <p className="mt-1 text-[12px] leading-relaxed text-slate-700">
                        决策理由：{decisionReason}
                      </p>
                    ) : null}

                    {dispatchedTitles.length > 0 ? (
                      <div className="mt-3 flex flex-col gap-2 border-t border-slate-200/80 pt-2.5">
                        <div className="flex items-center gap-1.5 text-[12px] text-slate-600">
                          <ListTree className="size-3.5" aria-hidden="true" />
                          <span>目标拆解（{dispatchedTitles.length} 个探索方向）</span>
                        </div>
                        {dispatchedTitles.map((branchTitle) => {
                          const branch = branchByTitle.get(branchTitle)
                          const planned = decisionBranches.find(
                            (item) => readString(item, ['title']) === branchTitle,
                          )
                          const objective =
                            branch?.objective ?? readString(planned ?? null, ['objective', 'task']) ?? ''
                          return (
                            <div
                              key={branchTitle}
                              className="rounded-md border border-slate-200 bg-white px-3 py-2"
                            >
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="text-[13px] font-medium text-slate-900">
                                  {branchTitle}
                                </span>
                                {branch ? (
                                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[12px] text-slate-700">
                                    {BRANCH_STATUS_LABEL[branch.status] ?? branch.status}
                                  </span>
                                ) : null}
                              </div>
                              {objective ? (
                                <p className="mt-1 text-[12px] leading-relaxed text-slate-700">
                                  目标：{objective}
                                </p>
                              ) : null}
                              {branch?.summary ? (
                                <p className="mt-1 text-[12px] leading-relaxed text-slate-700">
                                  阶段结论：{branch.summary}
                                </p>
                              ) : null}
                              {branch ? (
                                <button
                                  type="button"
                                  data-testid="planner-branch-link"
                                  aria-label={`进入分支 ${branchTitle}`}
                                  onClick={() => onSelectBranch(branch.branch_name)}
                                  className="mt-1.5 inline-flex items-center gap-1 rounded text-[12px] font-medium text-slate-900 transition-colors duration-150 hover:text-slate-900 hover:underline"
                                >
                                  进入分支探索
                                  <ArrowRight className="size-3" aria-hidden="true" />
                                </button>
                              ) : null}
                            </div>
                          )
                        })}
                      </div>
                    ) : null}
                  </article>
                )
              })
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
