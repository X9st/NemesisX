import type { CheckpointOut, FindingOut } from '@/api/types'
import { engagementStatusLabel } from '@/components/ui/StatusPill'
import { SEVERITY_LABEL } from '@/lib/findingStatus'

export type BranchState = 'running' | 'paused' | 'completed' | 'stalled'

export interface BranchSummary {
  name: string
  label: string
  steps: number
  state: BranchState
  statusLabel: string
  dotClass: string
}

const BRANCH_STATE_META: Record<BranchState, { label: string; dotClass: string }> = {
  running: { label: '运行中', dotClass: 'bg-ok' },
  paused: { label: '已暂停', dotClass: 'bg-warn' },
  completed: { label: '已完成', dotClass: 'bg-ink-subtle' },
  stalled: { label: '已停滞', dotClass: 'bg-danger' },
}

const TERMINAL_STATUSES: ReadonlySet<string> = new Set([
  'COMPLETED',
  'FAILED',
  'CANCELLED',
  'ARCHIVED',
])

function compareCheckpoints(a: CheckpointOut, b: CheckpointOut): number {
  const byTime = a.created_at.localeCompare(b.created_at)
  if (byTime !== 0) {
    return byTime
  }
  return a.id.localeCompare(b.id)
}

export function sortCheckpoints(checkpoints: readonly CheckpointOut[]): CheckpointOut[] {
  return [...checkpoints].sort(compareCheckpoints)
}

export function latestCheckpointFor(
  checkpoints: readonly CheckpointOut[],
  branch?: string | null,
): CheckpointOut | null {
  const scope =
    branch && branch !== 'all'
      ? checkpoints.filter((item) => item.branch_name === branch)
      : checkpoints
  if (scope.length === 0) {
    return null
  }
  return [...scope].sort(compareCheckpoints)[scope.length - 1] ?? null
}

function stepCountFor(items: readonly CheckpointOut[]): number {
  let maxSteps = 0
  for (const item of items) {
    const value = item.state_snapshot.step_count
    if (typeof value === 'number' && Number.isFinite(value)) {
      maxSteps = Math.max(maxSteps, value)
    }
  }
  if (maxSteps > 0) {
    return maxSteps
  }
  return items.filter((item) => item.node_type === 'TOOL_CALL').length
}

export function activeBranchFor(
  checkpoints: readonly CheckpointOut[],
  branchFilter: string,
): string {
  if (branchFilter !== 'all') {
    return branchFilter
  }
  return latestCheckpointFor(checkpoints)?.branch_name ?? 'main'
}

export function buildBranchSummaries(
  checkpoints: readonly CheckpointOut[],
  status: string,
  branchFilter: string,
): BranchSummary[] {
  const grouped = new Map<string, CheckpointOut[]>()
  grouped.set('main', [])
  for (const checkpoint of checkpoints) {
    const list = grouped.get(checkpoint.branch_name) ?? []
    list.push(checkpoint)
    grouped.set(checkpoint.branch_name, list)
  }
  const names = ['main', ...Array.from(grouped.keys()).filter((name) => name !== 'main').sort()]
  const activeBranch = activeBranchFor(checkpoints, branchFilter)
  return names.map((name) => {
    const items = grouped.get(name) ?? []
    let state: BranchState
    if (TERMINAL_STATUSES.has(status)) {
      state = 'completed'
    } else if (status === 'RUNNING' || status === 'DEGRADED') {
      state = name === activeBranch ? 'running' : 'stalled'
    } else {
      state = 'paused'
    }
    const meta = BRANCH_STATE_META[state]
    return {
      name,
      label: name === 'main' ? 'main' : name,
      steps: stepCountFor(items),
      state,
      statusLabel: meta.label,
      dotClass: meta.dotClass,
    }
  })
}

export function planningGoalFor(checkpoint: CheckpointOut | null): string {
  if (!checkpoint) {
    return '等待规划引擎生成规划目标'
  }
  const goals = checkpoint.state_snapshot.active_goals
  if (Array.isArray(goals)) {
    const text = goals
      .filter((goal): goal is string => typeof goal === 'string' && goal.trim() !== '')
      .join(' · ')
    if (text) {
      return text
    }
  }
  const summary = checkpoint.state_snapshot.working_memory_summary
  if (typeof summary === 'string' && summary.trim()) {
    return summary.trim()
  }
  for (const key of ['summary', 'plan', 'objective', 'title']) {
    const value = checkpoint.payload[key]
    if (typeof value === 'string' && value.trim()) {
      return value.trim()
    }
  }
  return '等待规划引擎生成规划目标'
}

export function planningDotClass(status: string): string {
  if (status === 'RUNNING' || status === 'DEGRADED') {
    return 'bg-ok'
  }
  if (status === 'FAILED' || status === 'CANCELLED') {
    return 'bg-danger'
  }
  if (status === 'PAUSED' || status === 'QUEUED') {
    return 'bg-warn'
  }
  return 'bg-ink-subtle'
}

export function planningStatusLabel(status: string): string {
  return engagementStatusLabel(status)
}

const SEVERITY_ORDER: Record<string, number> = {
  CRITICAL: 4,
  HIGH: 3,
  MEDIUM: 2,
  LOW: 1,
  INFO: 0,
}

export function severityRank(severity: string): number {
  return SEVERITY_ORDER[severity.toUpperCase()] ?? 0
}

export function severityText(severity: string): string {
  return SEVERITY_LABEL[severity.toUpperCase() as keyof typeof SEVERITY_LABEL] ?? severity
}

export function sortFindings(findings: readonly FindingOut[]): FindingOut[] {
  return [...findings].sort((a, b) => {
    const rank = severityRank(b.severity) - severityRank(a.severity)
    if (rank !== 0) {
      return rank
    }
    return b.created_at.localeCompare(a.created_at)
  })
}

export function taskAssetIds(
  checkpoints: readonly CheckpointOut[],
  findings: readonly FindingOut[],
): string[] {
  const ids = new Set<string>()
  for (const checkpoint of checkpoints) {
    const discovered = checkpoint.state_snapshot.discovered_endpoint_ids
    if (Array.isArray(discovered)) {
      for (const id of discovered) {
        if (typeof id === 'string' && id) {
          ids.add(id)
        }
      }
    }
  }
  for (const finding of findings) {
    if (finding.asset_id) {
      ids.add(finding.asset_id)
    }
  }
  return Array.from(ids)
}

export function pickFindingCheckpoint(
  finding: FindingOut,
  checkpoints: readonly CheckpointOut[],
): CheckpointOut | null {
  const discovery = checkpoints
    .filter(
      (item) =>
        item.node_type === 'FINDING_DISCOVERY' && item.payload.finding_id === finding.id,
    )
    .sort(compareCheckpoints)
  if (discovery.length > 0) {
    return discovery[discovery.length - 1] ?? null
  }
  if (finding.checkpoint_node_id) {
    return checkpoints.find((item) => item.id === finding.checkpoint_node_id) ?? null
  }
  return null
}

export function hasSevereFinding(findings: readonly FindingOut[]): boolean {
  return findings.some((finding) => {
    const severity = finding.severity.toUpperCase()
    return severity === 'CRITICAL' || severity === 'HIGH'
  })
}
