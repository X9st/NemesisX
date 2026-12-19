import { useEffect, useMemo, useRef } from 'react'
import { PanelLeftClose, PanelLeftOpen } from 'lucide-react'

import type { CheckpointOut, FindingOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { cn } from '@/components/ui/cn'
import { severityLabel, severityTone } from '@/lib/findingStatus'
import {
  buildBranchSummaries,
  latestCheckpointFor,
  planningDotClass,
  planningGoalFor,
  planningStatusLabel,
  sortFindings,
} from '@/features/workbench/workbenchUtils'

interface OutlineSidebarProps {
  collapsed: boolean
  onToggle: () => void
  checkpoints: readonly CheckpointOut[]
  status: string
  branchFilter: string
  onBranchSelect: (branch: string) => void
  findings: readonly FindingOut[]
  findingsLoading?: boolean
  onFindingSelect: (finding: FindingOut) => void
  scrollToFindingsToken?: number
}

export function OutlineSidebar({
  collapsed,
  onToggle,
  checkpoints,
  status,
  branchFilter,
  onBranchSelect,
  findings,
  findingsLoading = false,
  onFindingSelect,
  scrollToFindingsToken = 0,
}: OutlineSidebarProps) {
  const findingsSectionRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (scrollToFindingsToken > 0) {
      findingsSectionRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
    }
  }, [scrollToFindingsToken])

  const branches = useMemo(
    () => buildBranchSummaries(checkpoints, status, branchFilter),
    [checkpoints, status, branchFilter],
  )
  const plannedCheckpoint = useMemo(
    () => latestCheckpointFor(checkpoints, branchFilter === 'all' ? null : branchFilter),
    [checkpoints, branchFilter],
  )
  const goal = useMemo(() => planningGoalFor(plannedCheckpoint), [plannedCheckpoint])
  const sortedFindings = useMemo(() => sortFindings(findings), [findings])

  if (collapsed) {
    return (
      <aside
        aria-label="执行大纲"
        className="flex w-9 shrink-0 flex-col items-center border-r border-line bg-panel py-2"
      >
        <button
          type="button"
          onClick={onToggle}
          aria-label="展开执行大纲"
          title="展开执行大纲"
          className="flex size-7 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
        >
          <PanelLeftOpen className="size-4" aria-hidden="true" />
        </button>
      </aside>
    )
  }

  return (
    <aside
      aria-label="执行大纲"
      className="flex w-[220px] shrink-0 flex-col border-r border-line bg-panel"
    >
      <div className="flex h-9 shrink-0 items-center justify-between border-b border-line px-2.5">
        <span className="text-[13px] font-semibold tracking-wide text-ink-muted">
          执行大纲
        </span>
        <button
          type="button"
          onClick={onToggle}
          aria-label="收起执行大纲"
          title="收起执行大纲"
          className="flex size-7 items-center justify-center rounded-md text-ink-subtle transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
        >
          <PanelLeftClose className="size-4" aria-hidden="true" />
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <section className="border-b border-line px-2.5 py-2.5" aria-label="规划状态">
          <p className="text-[12px] font-semibold tracking-wide text-ink-subtle">
            规划状态
          </p>
          <div className="mt-1.5 flex items-center gap-1.5">
            <span
              className={cn('size-1.5 shrink-0 rounded-full', planningDotClass(status))}
              aria-hidden="true"
            />
            <span className="text-[13px] font-medium text-ink">规划引擎</span>
            <span className="ml-auto text-[12px] text-ink-subtle">
              {planningStatusLabel(status)}
            </span>
          </div>
          <p
            className="mt-1.5 line-clamp-3 text-[13px] leading-relaxed break-words text-ink-muted"
            title={goal}
          >
            {goal}
          </p>
        </section>

        <section className="border-b border-line px-2.5 py-2.5" aria-label="探索分支">
          <div className="flex items-center justify-between">
            <p className="text-[12px] font-semibold tracking-wide text-ink-subtle">
              探索分支 / 子任务
            </p>
            <span className="font-mono text-[12px] text-ink-subtle">{branches.length}</span>
          </div>
          <ul className="mt-1.5 flex flex-col gap-0.5">
            {branches.map((branch) => {
              const active = branchFilter === branch.name
              return (
                <li key={branch.name}>
                  <button
                    type="button"
                    onClick={() => onBranchSelect(branch.name)}
                    aria-pressed={active}
                    title={
                      active
                        ? `${branch.label} · ${branch.statusLabel} · 再次点击恢复全部路径`
                        : `${branch.label} · ${branch.statusLabel}`
                    }
                    className={cn(
                      'flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left transition-colors duration-150',
                      active
                        ? 'bg-accent-soft text-accent'
                        : 'text-ink-muted hover:bg-panel-raised hover:text-ink',
                    )}
                  >
                    <span
                      className={cn('size-1.5 shrink-0 rounded-full', branch.dotClass)}
                      aria-label={branch.statusLabel}
                      title={branch.statusLabel}
                    />
                    <span className="min-w-0 flex-1 truncate font-mono text-[13px]">
                      {branch.label}
                    </span>
                    <span className="shrink-0 font-mono text-[12px] text-ink-subtle">
                      {branch.steps} 步
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </section>

        <div ref={findingsSectionRef} data-testid="outline-findings">
          <section className="px-2.5 py-2.5" aria-label="已发现漏洞">
            <div className="flex items-center justify-between">
              <p className="text-[12px] font-semibold tracking-wide text-ink-subtle">
                已发现漏洞
              </p>
              <span className="font-mono text-[12px] text-ink-subtle">
                {findings.length}
              </span>
            </div>
            {sortedFindings.length === 0 ? (
              <p className="mt-1.5 px-1.5 text-[12px] text-ink-subtle">
                {findingsLoading ? '正在加载漏洞…' : '尚未发现漏洞'}
              </p>
            ) : (
              <ul className="mt-1.5 flex flex-col gap-0.5">
                {sortedFindings.map((finding) => (
                  <li key={finding.id}>
                    <button
                      type="button"
                      data-testid="outline-finding-item"
                      onClick={() => onFindingSelect(finding)}
                      title={`${severityLabel(finding.severity)} · ${finding.title}`}
                      className="flex w-full items-start gap-1.5 rounded-md px-1.5 py-1.5 text-left transition-colors duration-150 hover:bg-panel-raised"
                    >
                      <Badge
                        tone={severityTone(finding.severity)}
                        className="mt-px shrink-0 px-1.5 py-0 text-[12px]"
                      >
                        {severityLabel(finding.severity)}
                      </Badge>
                      <span className="min-w-0 flex-1 truncate text-[13px] leading-snug text-ink">
                        {finding.title}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </aside>
  )
}
