import type { CheckpointOut } from '@/api/types'

export type WorkbenchRole = 'planner' | 'executor' | 'verifier' | 'compactor'
export type CheckpointRole = WorkbenchRole | 'human'

export interface RoleMeta {
  key: WorkbenchRole
  label: string
  short: string
  text: string
  bg: string
  dot: string
}

export const ROLE_META: Record<WorkbenchRole, RoleMeta> = {
  planner: {
    key: 'planner',
    label: '规划引擎',
    short: '规划',
    text: 'text-accent',
    bg: 'bg-accent-soft',
    dot: 'bg-accent',
  },
  executor: {
    key: 'executor',
    label: '执行引擎',
    short: '执行',
    text: 'text-ok',
    bg: 'bg-ok/10',
    dot: 'bg-ok',
  },
  verifier: {
    key: 'verifier',
    label: '验证引擎',
    short: '验证',
    text: 'text-warn',
    bg: 'bg-warn/10',
    dot: 'bg-warn',
  },
  compactor: {
    key: 'compactor',
    label: '上下文整理',
    short: '整理',
    text: 'text-ink-subtle',
    bg: 'bg-panel-raised',
    dot: 'bg-ink-subtle',
  },
}

export const WORKBENCH_ROLES: readonly WorkbenchRole[] = [
  'planner',
  'executor',
  'verifier',
  'compactor',
]

export const HUMAN_ROLE_META = {
  label: '人工指令',
  text: 'text-accent',
  bg: 'bg-accent-soft',
} as const

export function isVerificationTool(toolName: string): boolean {
  return /playbook|retest|verif/i.test(toolName)
}

function toolNameFor(checkpoint: CheckpointOut): string {
  const payload = checkpoint.payload ?? {}
  const value = payload.tool ?? payload.tool_name ?? payload.name
  return typeof value === 'string' ? value : ''
}

export function checkpointRole(checkpoint: CheckpointOut): CheckpointRole {
  switch (checkpoint.node_type) {
    case 'TOOL_CALL':
      return isVerificationTool(toolNameFor(checkpoint)) ? 'verifier' : 'executor'
    case 'FINDING_DISCOVERY':
      return 'verifier'
    case 'COMPACTION':
      return 'compactor'
    case 'HUMAN_INTERVENTION':
      return 'human'
    default:
      return 'planner'
  }
}

export function roleMetaForCheckpoint(checkpoint: CheckpointOut): RoleMeta | typeof HUMAN_ROLE_META {
  const role = checkpointRole(checkpoint)
  return role === 'human' ? HUMAN_ROLE_META : ROLE_META[role]
}

function latestCheckpoint(items: readonly CheckpointOut[]): CheckpointOut | null {
  if (items.length === 0) {
    return null
  }
  return [...items].sort((a, b) => {
    const byTime = a.created_at.localeCompare(b.created_at)
    return byTime !== 0 ? byTime : a.id.localeCompare(b.id)
  })[items.length - 1] ?? null
}

/** Derive the active collaboration role from the latest checkpoint while running. */
export function activeRoleFor(
  checkpoints: readonly CheckpointOut[],
  status: string,
): WorkbenchRole | null {
  if (!['RUNNING', 'DEGRADED', 'QUEUED'].includes(status)) {
    return null
  }
  const latest = latestCheckpoint(checkpoints)
  if (!latest) {
    return 'planner'
  }
  const role = checkpointRole(latest)
  return role === 'human' ? 'planner' : role
}
