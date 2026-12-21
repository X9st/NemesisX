import { useEffect, useMemo, useRef, type ReactNode } from 'react'
import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CirclePause,
  CircleX,
  LoaderCircle,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Plus,
  SkipForward,
  Sparkles,
} from 'lucide-react'

import type { CheckpointOut, ExplorationBranchOut, FindingOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { TokenUsage } from '@/components/ui/TokenUsage'
import { cn } from '@/components/ui/cn'
import { severityLabel, severityTone } from '@/lib/findingStatus'
import { activeRoleFor } from '@/features/workbench/roleStyles'
import {
  buildBranchSummaries,
  plannerDecisionCountFor,
  sortFindings,
  type BranchState,
} from '@/features/workbench/workbenchUtils'

interface OutlineSidebarProps {
  collapsed: boolean
  onToggle: () => void
  checkpoints: readonly CheckpointOut[]
  status: string
  branchFilter: string
  onBranchSelect: (branch: string) => void
  findings: readonly FindingOut[]
  onFindingSelect: (finding: FindingOut) => void
  scrollToFindingsToken?: number
  branchMeta?: readonly ExplorationBranchOut[]
  plannerSelected?: boolean
  onPlannerSelect?: () => void
  onAgentSelect?: () => void
  onNewAgentSession?: () => void
  onBranchSkip?: (branchName: string) => void
  promptTokens?: number
  cachedTokens?: number
  completionTokens?: number
}

function BranchStatusIcon({ state, label }: { state: BranchState; label: string }) {
  let icon: ReactNode
  if (state === 'running') {
    icon = <LoaderCircle className="size-3.5 animate-spin text-slate-500" aria-hidden="true" />
  } else if (state === 'completed') {
    icon = <CircleCheck className="size-3.5 text-slate-500" aria-hidden="true" />
  } else if (state === 'failed' || state === 'stalled') {
    icon = <CircleX className="size-3.5 text-red-500" aria-hidden="true" />
  } else if (state === 'paused') {
    icon = <CirclePause className="size-3.5 text-amber-500" aria-hidden="true" />
  } else if (state === 'cancelled') {
    icon = <CircleAlert className="size-3.5 text-slate-500" aria-hidden="true" />
  } else {
    icon = <CircleDashed className="size-3.5 text-slate-500" aria-hidden="true" />
  }
  return (
    <span
      aria-label={label}
      title={label}
      className="inline-flex shrink-0 items-center justify-center"
    >
      {icon}
    </span>
  )
}

export function OutlineSidebar({
  collapsed,
  onToggle,
  checkpoints,
  status,
  branchFilter,
  onBranchSelect,
  findings,
  onFindingSelect,
  scrollToFindingsToken = 0,
  branchMeta = [],
  plannerSelected = false,
  onPlannerSelect,
  onAgentSelect,
  onNewAgentSession,
  onBranchSkip,
  promptTokens = 0,
  cachedTokens = 0,
  completionTokens = 0,
}: OutlineSidebarProps) {
  const findingsSectionRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const target = findingsSectionRef.current
    if (scrollToFindingsToken > 0 && target) {
      target.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
    }
  }, [scrollToFindingsToken])

  const branches = useMemo(
    () => buildBranchSummaries(checkpoints, status, branchFilter, branchMeta),
    [checkpoints, status, branchFilter, branchMeta],
  )
  const sortedFindings = useMemo(() => sortFindings(findings), [findings])
  const activeRole = useMemo(() => activeRoleFor(checkpoints, status), [checkpoints, status])
  const plannerDecisionCount = useMemo(
    () => plannerDecisionCountFor(checkpoints),
    [checkpoints],
  )
  const skipTarget = useMemo(() => {
    const pending = branches.filter((branch) => branch.state === 'pending')
    return pending.find((branch) => branch.name === branchFilter) ?? pending[0] ?? null
  }, [branches, branchFilter])
  const tokenUsage = {
    prompt_tokens: promptTokens,
    cached_tokens: cachedTokens,
    completion_tokens: completionTokens,
  }
  const agentSelected = branchFilter === 'all'
  const plannerRunning = activeRole === 'planner' && status === 'RUNNING'

  if (collapsed) {
    return (
      <aside
        aria-label="执行大纲"
        className="flex w-10 shrink-0 flex-col items-center rounded-xl border border-slate-200/80 bg-white py-2 shadow-sm"
      >
        <button
          type="button"
          onClick={onToggle}
          aria-label="展开执行大纲"
          title="展开执行大纲"
          className="flex size-7 items-center justify-center rounded-lg text-slate-500 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-700"
        >
          <PanelLeftOpen className="size-4" aria-hidden="true" />
        </button>
      </aside>
    )
  }

  const selectAgent = (): void => {
    if (onAgentSelect) {
      onAgentSelect()
    } else {
      onBranchSelect('all')
    }
  }

  return (
    <aside
      aria-label="执行大纲"
      className="flex w-[228px] shrink-0 flex-col overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-sm"
    >
      <div className="flex shrink-0 flex-col gap-1 px-3 pt-2 pb-1.5">
        <div className="flex h-6 items-center gap-2">
          <span className="shrink-0 text-[13px] font-semibold tracking-wide text-slate-900">
            执行大纲
          </span>
          <span className="flex-1" />
          <button
            type="button"
            onClick={onToggle}
            aria-label="收起执行大纲"
            title="收起执行大纲"
            className="flex size-6 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-700"
          >
            <PanelLeftClose className="size-4" aria-hidden="true" />
          </button>
        </div>
        <TokenUsage usage={tokenUsage} className="text-[12px]" />
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        <section aria-label="主 Agent">
          <div className="flex h-6 items-center justify-between gap-2 px-2 pt-1">
            <p className="text-[12px] font-medium text-slate-600">主 Agent</p>
            <button
              type="button"
              data-testid="new-agent-button"
              aria-label="新建主 Agent 会话"
              title="新建主 Agent 会话（回到主 Agent 并聚焦输入框）"
              onClick={() => (onNewAgentSession ? onNewAgentSession() : selectAgent())}
              className="inline-flex items-center gap-0.5 rounded-md px-1 py-0.5 text-[12px] text-slate-600 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900"
            >
              <Plus className="size-3" aria-hidden="true" />
              新建
            </button>
          </div>
          <button
            type="button"
            data-testid="main-agent-button"
            aria-pressed={agentSelected}
            onClick={selectAgent}
            title="主 Agent · 会话 #1（与主 Agent 对话并下发指令）"
            className={cn(
              'mt-0.5 flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left transition-colors duration-150',
              agentSelected
                ? 'bg-slate-100 text-slate-900'
                : 'text-slate-800 hover:bg-slate-50 hover:text-slate-900',
            )}
          >
            <MessageSquare
              className={cn(
                'size-3.5 shrink-0',
                agentSelected ? 'text-slate-700' : 'text-slate-600',
              )}
              aria-hidden="true"
            />
            <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
              主 Agent · 会话 #1
            </span>
          </button>
        </section>

        <section aria-label="规划引擎" className="mt-3">
          <p className="px-2 pt-1 pb-1 text-[12px] font-medium text-slate-600">规划引擎</p>
          <button
            type="button"
            data-testid="planner-view-button"
            aria-pressed={plannerSelected}
            onClick={() => onPlannerSelect?.()}
            title={`规划引擎 · 态势研判（决策 ${plannerDecisionCount} 次）`}
            className={cn(
              'flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left transition-colors duration-150',
              plannerSelected
                ? 'bg-slate-100 text-slate-900'
                : 'text-slate-800 hover:bg-slate-50 hover:text-slate-900',
            )}
          >
            {plannerRunning ? (
              <LoaderCircle
                className="size-3.5 shrink-0 animate-spin text-slate-500"
                aria-label="规划运行中"
              />
            ) : (
              <Sparkles
                className={cn(
                  'size-3.5 shrink-0',
                  plannerSelected ? 'text-slate-700' : 'text-slate-600',
                )}
                aria-hidden="true"
              />
            )}
            <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
              规划引擎 · 态势研判
            </span>
            <span
              className="shrink-0 text-[12px] text-slate-600 tabular-nums"
              title="规划决策次数"
            >
              {plannerDecisionCount} 次决策
            </span>
          </button>
        </section>

        <section aria-label="执行节点" className="mt-3">
          <div className="flex h-6 items-center justify-between gap-2 px-2">
            <p className="min-w-0 truncate text-[12px] font-medium text-slate-600">
              执行节点 (Workers)
            </p>
            <div className="flex shrink-0 items-center gap-0.5">
              {skipTarget && onBranchSkip ? (
                <button
                  type="button"
                  data-testid={`branch-skip-${skipTarget.name}`}
                  aria-label={`跳过待探索方向 ${skipTarget.title}`}
                  title={`跳过该探索方向：${skipTarget.title}`}
                  onClick={() => onBranchSkip(skipTarget.name)}
                  className="flex size-5 items-center justify-center rounded-md text-slate-500 transition-colors duration-150 hover:bg-slate-100 hover:text-red-500"
                >
                  <SkipForward className="size-3" aria-hidden="true" />
                </button>
              ) : null}
              <button
                type="button"
                disabled
                aria-label="暂停执行节点（只读视图）"
                title="暂停执行节点（只读视图，后续里程碑开放）"
                className="flex size-5 cursor-not-allowed items-center justify-center rounded-md text-slate-400 opacity-60"
              >
                <Pause className="size-3" aria-hidden="true" />
              </button>
            </div>
          </div>
          <ul className="mt-0.5 flex flex-col gap-0.5">
            {branches.map((branch, index) => {
              const active = branchFilter === branch.name
              return (
                <li key={branch.name}>
                  <button
                    type="button"
                    data-branch-name={branch.name}
                    data-testid={`branch-button-${branch.name}`}
                    onClick={() => onBranchSelect(branch.name)}
                    aria-pressed={active}
                    title={[
                      `${branch.title} · ${branch.statusLabel}`,
                      `底层分支 ID：${branch.name}`,
                      ...(active ? ['当前已选中'] : []),
                    ].join('\n')}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left transition-colors duration-150',
                      active
                        ? 'bg-slate-100 text-slate-900'
                        : 'text-slate-800 hover:bg-slate-50 hover:text-slate-900',
                    )}
                  >
                    <BranchStatusIcon state={branch.state} label={branch.statusLabel} />
                    <span className="shrink-0 text-[12px] text-slate-500 tabular-nums">
                      #{index + 1}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[13px] leading-snug font-medium">
                      {branch.title}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </section>

        {sortedFindings.length > 0 ? (
          <div ref={findingsSectionRef} data-testid="outline-findings" className="mt-3">
            <section aria-label="已发现漏洞">
              <p className="px-2 pb-1 text-[12px] font-medium text-slate-600">已发现漏洞</p>
              <ul className="flex flex-col gap-0.5">
                {sortedFindings.map((finding) => (
                  <li key={finding.id}>
                    <button
                      type="button"
                      data-testid="outline-finding-item"
                      onClick={() => onFindingSelect(finding)}
                      title={`${severityLabel(finding.severity)} · ${finding.title}`}
                      className="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left transition-colors duration-150 hover:bg-slate-50"
                    >
                      <Badge
                        tone={severityTone(finding.severity)}
                        className="shrink-0 px-1.5 py-0 text-[12px]"
                      >
                        {severityLabel(finding.severity)}
                      </Badge>
                      <span className="min-w-0 flex-1 truncate text-[13px] leading-snug text-slate-900">
                        {finding.title}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        ) : null}
      </div>
    </aside>
  )
}
