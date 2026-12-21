import type { CheckpointOut } from '@/api/types'
import type { CheckpointNodeType, Severity } from '@/lib/enums'
import { SEVERITY_LABEL } from '@/lib/findingStatus'
import { vulnClassLabel } from '@/lib/labels'

export type NodeKind =
  | 'branch'
  | 'plan'
  | 'tool'
  | 'toolGroup'
  | 'finding'
  | 'compaction'

export type NodeTone = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger'

export interface GraphNodePresentation {
  kind: NodeKind
  label: string
  subtitle: string
  badge: string | null
  tone: NodeTone
  toolName: string | null
  statusCode: number | null
  blocked: boolean
  severity: string | null
}

export function nodeKindFor(nodeType: CheckpointNodeType): NodeKind {
  switch (nodeType) {
    case 'TOOL_CALL':
      return 'tool'
    case 'FINDING_DISCOVERY':
      return 'finding'
    case 'COMPACTION':
      return 'compaction'
    default:
      return 'plan'
  }
}

export function nodeTypeLabel(nodeType: CheckpointNodeType): string {
  switch (nodeType) {
    case 'PLAN':
      return '任务规划'
    case 'TOOL_CALL':
      return '工具调用'
    case 'SAST_HYPOTHESIS':
      return '源码风险线索'
    case 'COMPACTION':
      return '上下文整理'
    case 'HUMAN_INTERVENTION':
      return '人工干预'
    case 'FINDING_DISCOVERY':
      return '漏洞发现'
    default:
      return nodeType
  }
}

function readRecord(
  source: Record<string, unknown> | null,
  key: string,
): Record<string, unknown> | null {
  if (!source) {
    return null
  }
  const value = source[key]
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function readString(
  source: Record<string, unknown> | null,
  keys: readonly string[],
): string | null {
  if (!source) {
    return null
  }
  for (const key of keys) {
    const value = source[key]
    if (typeof value === 'string' && value.trim()) {
      return value.trim()
    }
  }
  return null
}

function readNumber(
  source: Record<string, unknown> | null,
  keys: readonly string[],
): number | null {
  if (!source) {
    return null
  }
  for (const key of keys) {
    const value = source[key]
    if (typeof value === 'number' && Number.isFinite(value)) {
      return value
    }
  }
  return null
}

function readGoals(snapshot: Record<string, unknown>): string {
  const goals = snapshot.active_goals
  if (Array.isArray(goals)) {
    const parts = goals.filter(
      (item): item is string => typeof item === 'string' && item.trim() !== '',
    )
    return parts.join(' · ')
  }
  if (typeof goals === 'string') {
    return goals
  }
  return ''
}

function severityTone(severity: string | null): NodeTone {
  switch ((severity ?? '').toUpperCase()) {
    case 'CRITICAL':
    case 'HIGH':
      return 'danger'
    case 'MEDIUM':
      return 'warn'
    default:
      return 'accent'
  }
}

/** Derive display fields for a checkpoint node (pure, used by nodes and timeline). */
export function describeCheckpoint(checkpoint: CheckpointOut): GraphNodePresentation {
  const payload = checkpoint.payload
  const snapshot = checkpoint.state_snapshot
  const kind = nodeKindFor(checkpoint.node_type)

  switch (checkpoint.node_type) {
    case 'TOOL_CALL': {
      const args = readRecord(payload, 'arguments') ?? readRecord(payload, 'args')
      const response = readRecord(payload, 'response')
      const result = readRecord(payload, 'result')
      const toolName = readString(payload, ['tool', 'tool_name', 'name'])
      const method = readString(args, ['method']) ?? readString(payload, ['method'])
      const url = readString(args, ['url', 'path']) ?? readString(payload, ['url', 'path'])
      const requestLabel = method && url ? `${method} ${url}` : (url ?? null)
      const statusCode =
        readNumber(payload, ['status_code']) ??
        readNumber(result, ['status_code']) ??
        readNumber(response, ['status_code'])
      const blockReason =
        readString(payload, ['block_reason']) ?? readString(result, ['block_reason'])
      const blocked = payload.blocked === true || Boolean(blockReason)
      const tone: NodeTone = blocked
        ? 'danger'
        : statusCode === null
          ? 'neutral'
          : statusCode >= 500
            ? 'danger'
            : statusCode >= 400
              ? 'warn'
              : statusCode >= 200 && statusCode < 300
                ? 'ok'
                : 'neutral'
      return {
        kind,
        label: toolName ?? requestLabel ?? '工具调用',
        subtitle: toolName && requestLabel ? requestLabel : (blockReason ?? ''),
        badge: blocked ? '已拦截' : statusCode !== null ? String(statusCode) : '工具',
        tone,
        toolName,
        statusCode,
        blocked,
        severity: null,
      }
    }
    case 'FINDING_DISCOVERY': {
      const severity = readString(payload, ['severity'])
      const vulnClass = readString(payload, ['vuln_class'])
      const label = readString(payload, ['title', 'summary']) ?? vulnClass ?? '发现漏洞'
      const classLabel = vulnClassLabel(vulnClass)
      return {
        kind,
        label,
        subtitle:
          (classLabel && classLabel !== label
            ? classLabel
            : readString(snapshot, ['working_memory_summary'])) ?? '',
        badge: severity
          ? (SEVERITY_LABEL[severity.toUpperCase() as Severity] ?? severity)
          : '漏洞',
        tone: severityTone(severity),
        toolName: null,
        statusCode: null,
        blocked: false,
        severity,
      }
    }
    case 'COMPACTION': {
      return {
        kind,
        label: readString(payload, ['summary', 'title']) ?? '上下文整理',
        subtitle: readString(snapshot, ['working_memory_summary']) ?? '',
        badge: '压缩',
        tone: 'neutral',
        toolName: null,
        statusCode: null,
        blocked: false,
        severity: null,
      }
    }
    case 'SAST_HYPOTHESIS': {
      const file = readString(payload, ['file_path', 'file', 'path'])
      const sink = readString(payload, ['sink', 'hypothesis'])
      return {
        kind,
        label: file ?? sink ?? '源码风险线索',
        subtitle: sink ?? readString(snapshot, ['working_memory_summary']) ?? '',
        badge: '源码线索',
        tone: 'accent',
        toolName: null,
        statusCode: null,
        blocked: false,
        severity: null,
      }
    }
    case 'HUMAN_INTERVENTION': {
      return {
        kind,
        label:
          readString(payload, ['instruction_override', 'instruction', 'summary']) ??
          '人工干预',
        subtitle: checkpoint.branch_name,
        badge: '人工',
        tone: 'warn',
        toolName: null,
        statusCode: null,
        blocked: false,
        severity: null,
      }
    }
    default: {
      const summary = readString(snapshot, ['working_memory_summary'])
      const rootNode = payload.root === true
      const goals = readGoals(snapshot)
      const fallbackLabel = rootNode
        ? (goals.split(' · ')[0] || '任务根节点')
        : '任务规划'
      return {
        kind,
        label:
          readString(payload, ['summary', 'plan', 'title', 'objective']) ?? fallbackLabel,
        subtitle: goals || (summary ?? ''),
        badge: rootNode ? '任务目标' : '规划',
        tone: rootNode ? 'accent' : 'neutral',
        toolName: null,
        statusCode: null,
        blocked: false,
        severity: null,
      }
    }
  }
}

