import type { AssetOut, CheckpointOut, ExplorationBranchOut, FindingOut } from '@/api/types'
import { SEVERITY_LABEL, severityLabel } from '@/lib/findingStatus'
import { assetTypeLabel } from '@/lib/labels'

export type BranchState =
  | 'pending'
  | 'running'
  | 'paused'
  | 'completed'
  | 'stalled'
  | 'failed'
  | 'cancelled'

export type BranchSource = 'AUTO' | 'HUMAN' | 'MAIN' | 'LEGACY'

export interface BranchSummary {
  name: string
  title: string
  source: BranchSource
  sourceLabel: string
  steps: number
  state: BranchState
  statusLabel: string
  dotClass: string
}

const BRANCH_STATE_META: Record<BranchState, { label: string; dotClass: string }> = {
  pending: { label: '待探索', dotClass: 'bg-ink-subtle' },
  running: { label: '运行中', dotClass: 'bg-ok' },
  paused: { label: '已暂停', dotClass: 'bg-warn' },
  completed: { label: '已完成', dotClass: 'bg-ink-subtle' },
  stalled: { label: '已停滞', dotClass: 'bg-danger' },
  failed: { label: '失败', dotClass: 'bg-danger' },
  cancelled: { label: '已取消', dotClass: 'bg-ink-subtle' },
}

const BRANCH_SOURCE_LABEL: Record<BranchSource, string> = {
  AUTO: '自动规划',
  HUMAN: '人工指令',
  MAIN: '主路径',
  LEGACY: '历史分支',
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
  if (branchFilter && branchFilter !== 'all' && branchFilter !== 'planner') {
    return branchFilter
  }
  return latestCheckpointFor(checkpoints)?.branch_name ?? 'main'
}

function branchStateFromStatus(status: string): BranchState {
  switch (status) {
    case 'PENDING':
      return 'pending'
    case 'RUNNING':
      return 'running'
    case 'COMPLETED':
      return 'completed'
    case 'FAILED':
      return 'failed'
    case 'PAUSED':
      return 'paused'
    case 'CANCELLED':
      return 'cancelled'
    default:
      return 'completed'
  }
}

function instructionTitleFor(items: readonly CheckpointOut[]): string | null {
  for (const item of items) {
    const payload = item.payload ?? {}
    const title = payload.branch_title
    if (typeof title === 'string' && title.trim()) {
      return title.trim()
    }
    const instruction = payload.instruction_override
    if (typeof instruction === 'string' && instruction.trim()) {
      const firstLine = instruction.trim().split('\n')[0]?.trim() ?? ''
      if (firstLine) {
        return firstLine.length > 44 ? `${firstLine.slice(0, 43)}…` : firstLine
      }
    }
  }
  return null
}

function legacyStateFor(
  name: string,
  items: readonly CheckpointOut[],
  status: string,
  activeBranch: string,
): BranchState {
  if (TERMINAL_STATUSES.has(status)) {
    return 'completed'
  }
  if (status === 'RUNNING' || status === 'DEGRADED') {
    if (name === activeBranch) {
      return 'running'
    }
    return items.length > 0 ? 'stalled' : 'pending'
  }
  return 'paused'
}

export function buildBranchSummaries(
  checkpoints: readonly CheckpointOut[],
  status: string,
  branchFilter: string,
  branchMeta: readonly ExplorationBranchOut[] = [],
): BranchSummary[] {
  const grouped = new Map<string, CheckpointOut[]>()
  grouped.set('main', [])
  for (const checkpoint of checkpoints) {
    const list = grouped.get(checkpoint.branch_name) ?? []
    list.push(checkpoint)
    grouped.set(checkpoint.branch_name, list)
  }
  const metaMap = new Map<string, ExplorationBranchOut>()
  for (const meta of branchMeta) {
    metaMap.set(meta.branch_name, meta)
    if (!grouped.has(meta.branch_name)) {
      grouped.set(meta.branch_name, [])
    }
  }
  const orderedNames: string[] = ['main']
  const sortedMeta = [...branchMeta].sort((a, b) => {
    const byPriority = (a.priority ?? 100) - (b.priority ?? 100)
    if (byPriority !== 0) {
      return byPriority
    }
    return a.created_at.localeCompare(b.created_at)
  })
  for (const meta of sortedMeta) {
    if (!orderedNames.includes(meta.branch_name)) {
      orderedNames.push(meta.branch_name)
    }
  }
  const extraNames = Array.from(grouped.keys())
    .filter((name) => !orderedNames.includes(name))
    .sort((a, b) => {
      const aTime = grouped.get(a)?.[0]?.created_at ?? ''
      const bTime = grouped.get(b)?.[0]?.created_at ?? ''
      return aTime.localeCompare(bTime) || a.localeCompare(b)
    })
  orderedNames.push(...extraNames)
  const activeBranch = activeBranchFor(checkpoints, branchFilter)
  return orderedNames.map((name) => {
    const items = grouped.get(name) ?? []
    const meta = metaMap.get(name)
    const inferredTitle = instructionTitleFor(items)
    let source: BranchSource = 'LEGACY'
    if (meta?.source === 'AUTO') {
      source = 'AUTO'
    } else if (meta?.source === 'HUMAN') {
      source = 'HUMAN'
    } else if (name === 'main') {
      source = 'MAIN'
    } else if (inferredTitle || name.startsWith('cmd-')) {
      source = 'HUMAN'
    }
    const title =
      meta?.title?.trim() ||
      inferredTitle ||
      (name === 'main'
        ? '主任务'
        : name.startsWith('cmd-')
          ? '人工指令探索'
          : name)
    const state = meta
      ? branchStateFromStatus(meta.status)
      : legacyStateFor(name, items, status, activeBranch)
    const metaState = BRANCH_STATE_META[state]
    return {
      name,
      title,
      source,
      sourceLabel: BRANCH_SOURCE_LABEL[source],
      steps: Math.max(meta?.steps ?? 0, stepCountFor(items)),
      state,
      statusLabel: metaState.label,
      dotClass: metaState.dotClass,
    }
  })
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

const BUDGET_EXHAUSTED_REASONS: ReadonlySet<string> = new Set([
  'TOKEN_BUDGET_EXCEEDED',
  'TOKEN_BUDGET_EXHAUSTED',
])

export function isBudgetExhausted(reason: string | null | undefined): boolean {
  return Boolean(reason && BUDGET_EXHAUSTED_REASONS.has(reason))
}

export interface DiscoveredClue {
  kind: string
  value: string
}

export function collectDiscoveredClues(
  checkpoints: readonly CheckpointOut[],
): DiscoveredClue[] {
  const unique = new Map<string, DiscoveredClue>()
  for (const checkpoint of checkpoints) {
    const snapshot = checkpoint.state_snapshot as Record<string, unknown>
    const clues = snapshot?.discovered_clues
    if (!Array.isArray(clues)) {
      continue
    }
    for (const raw of clues) {
      if (typeof raw !== 'object' || raw === null) {
        continue
      }
      const item = raw as Record<string, unknown>
      const kind = typeof item.kind === 'string' ? item.kind.trim() : ''
      const value = typeof item.value === 'string' ? item.value.trim() : ''
      if (!kind || !value) {
        continue
      }
      const key = `${kind}::${value}`
      if (!unique.has(key)) {
        unique.set(key, { kind, value })
      }
    }
  }
  return Array.from(unique.values())
}

export interface MentionOption {
  id: string
  kind: 'asset' | 'finding'
  label: string
  hint: string
}

/** Options for the composer `@` mention listbox: task assets first, then findings. */
export function buildMentionOptions(
  assets: readonly AssetOut[],
  findings: readonly FindingOut[],
): MentionOption[] {
  return [
    ...assets.map((asset) => ({
      id: `asset:${asset.id}`,
      kind: 'asset' as const,
      label: asset.identifier,
      hint: assetTypeLabel(asset.asset_type),
    })),
    ...findings.map((finding) => ({
      id: `finding:${finding.id}`,
      kind: 'finding' as const,
      label: finding.title,
      hint: severityLabel(finding.severity),
    })),
  ]
}

export function plannerDecisionCountFor(checkpoints: readonly CheckpointOut[]): number {
  return checkpoints.filter((checkpoint) => {
    if (checkpoint.branch_name !== 'main' || checkpoint.node_type !== 'PLAN') {
      return false
    }
    const payload = checkpoint.payload ?? {}
    return (
      payload.finalized === true ||
      payload.finalize_rejected === true ||
      payload.decision !== undefined ||
      Array.isArray(payload.dispatched_branches)
    )
  }).length
}
