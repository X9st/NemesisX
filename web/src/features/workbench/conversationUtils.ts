import type { CheckpointOut } from '@/api/types'
import type { TrafficEntry } from '@/stores/eventStore'

export type UnknownRecord = Record<string, unknown>

export function readRecord(value: unknown): UnknownRecord | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as UnknownRecord)
    : null
}

export function readString(source: UnknownRecord | null, keys: readonly string[]): string | null {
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

export function readNumber(source: UnknownRecord | null, keys: readonly string[]): number | null {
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

function compactArgsSummary(args: UnknownRecord): string {
  const entries = Object.entries(args)
  if (entries.length === 0) {
    return ''
  }
  const text = entries
    .map(([key, value]) => {
      const rendered =
        typeof value === 'string' ? value : JSON.stringify(value) ?? String(value)
      return `${key}=${rendered}`
    })
    .join(' ')
  return text.length > 90 ? `${text.slice(0, 90)}…` : text
}

export interface ToolCallModel {
  toolName: string
  argsSummary: string
  durationMs: number | null
  success: boolean
  blocked: boolean
  statusCode: number | null
  error: string | null
  args: UnknownRecord
  result: UnknownRecord
  hasTraffic: boolean
  hasSource: boolean
}

export function buildToolCallModel(
  checkpoint: CheckpointOut,
  traffic: readonly TrafficEntry[],
): ToolCallModel {
  const payload = readRecord(checkpoint.payload) ?? {}
  const args =
    readRecord(payload.arguments) ?? readRecord(payload.args) ?? {}
  const result =
    readRecord(payload.result) ?? readRecord(payload.response) ?? {}
  const toolName = readString(payload, ['tool', 'tool_name', 'name']) ?? '工具调用'
  const method = readString(args, ['method']) ?? readString(payload, ['method'])
  const url = readString(args, ['url', 'path']) ?? readString(payload, ['url', 'path'])
  let argsSummary = '—'
  if (method && url) {
    argsSummary = `${method} ${url}`
  } else if (url) {
    argsSummary = url
  } else if (method) {
    argsSummary = method
  } else {
    const compact = compactArgsSummary(args)
    if (compact) {
      argsSummary = compact
    }
  }
  const statusCode =
    readNumber(payload, ['status_code']) ??
    readNumber(result, ['status_code']) ??
    readNumber(payload, ['statusCode'])
  const blockReason =
    readString(payload, ['block_reason']) ?? readString(result, ['block_reason'])
  const blocked = payload.blocked === true || result.blocked === true || Boolean(blockReason)
  const error = readString(payload, ['error']) ?? readString(result, ['error'])
  const trafficMatch = traffic.find((entry) => entry.checkpoint_node_id === checkpoint.id)
  const durationMs =
    readNumber(payload, ['duration_ms', 'durationMs']) ??
    readNumber(result, ['duration_ms', 'durationMs', 'latency_ms']) ??
    (trafficMatch ? trafficMatch.latency_ms : null)
  const httpOk =
    statusCode === null ? null : statusCode >= 200 && statusCode < 400
  const explicitSuccess =
    result.status === 'TASK_STATUS_SUCCEEDED' ||
    result.exit_code === 0 ||
    result.verdict === 'FIXED'
  const success = !blocked && !error && (httpOk ?? explicitSuccess ?? true)
  const hasSource = Boolean(
    readString(payload, [
      'source',
      'code',
      'snippet',
      'hypothesis',
      'hypothesis_md',
      'file_path',
      'file',
      'path',
    ]) ?? readString(result, ['source', 'code', 'snippet']),
  )
  return {
    toolName,
    argsSummary,
    durationMs,
    success,
    blocked,
    statusCode,
    error,
    args,
    result,
    hasTraffic: Boolean(url || method || statusCode !== null || trafficMatch),
    hasSource,
  }
}

export function reasoningMarkdownFor(checkpoint: CheckpointOut): string | null {
  const snapshotSummary =
    typeof checkpoint.state_snapshot.working_memory_summary === 'string'
      ? checkpoint.state_snapshot.working_memory_summary.trim()
      : ''
  const payload = readRecord(checkpoint.payload)
  if (checkpoint.node_type === 'COMPACTION') {
    return readString(payload, ['summary', 'title']) ?? (snapshotSummary || null)
  }
  if (checkpoint.node_type === 'SAST_HYPOTHESIS') {
    return (
      readString(payload, ['hypothesis', 'hypothesis_md', 'sink']) ??
      (snapshotSummary || null)
    )
  }
  return (
    snapshotSummary ||
    readString(payload, ['summary', 'plan', 'objective', 'title']) ||
    null
  )
}

export function humanInstructionFor(checkpoint: CheckpointOut): string {
  const payload = readRecord(checkpoint.payload)
  return (
    readString(payload, ['instruction_override', 'instruction', 'summary']) ?? '人工干预'
  )
}

export interface CheckpointAttachment {
  id: string
  filename: string
  contentType: string | null
  sizeBytes: number | null
  sha256: string | null
  objectKey: string | null
  textExcerpt: string | null
}

/** Read `payload.attachments` on a HUMAN_INTERVENTION checkpoint, ignoring malformed entries. */
export function attachmentsFor(checkpoint: CheckpointOut): CheckpointAttachment[] {
  const payload = readRecord(checkpoint.payload)
  const raw = payload?.attachments
  if (!Array.isArray(raw)) {
    return []
  }
  const items: CheckpointAttachment[] = []
  for (const entry of raw) {
    const record = readRecord(entry)
    const filename = readString(record, ['filename', 'name'])
    if (!record || !filename) {
      continue
    }
    items.push({
      id: readString(record, ['id']) ?? filename,
      filename,
      contentType: readString(record, ['content_type']),
      sizeBytes: readNumber(record, ['size_bytes']),
      sha256: readString(record, ['sha256']),
      objectKey: readString(record, ['object_key']),
      textExcerpt: readString(record, ['text_excerpt']),
    })
  }
  return items
}
