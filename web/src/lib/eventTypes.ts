import type { CheckpointOut } from '@/api/types'
import {
  isCheckpointNodeType,
  isEngagementStatus,
  type CheckpointNodeType,
  type EngagementStatus,
} from '@/lib/enums'

export interface TrafficTelemetryData {
  method: string
  url: string
  status_code: number
  latency_ms: number
  response_bytes: number
  block_reason: string | null
  evidence_sha256: string | null
  checkpoint_node_id: string | null
}

export interface ToolOutputChunkData {
  task_id: string
  stream: string
  text: string
  seq: number
}

export interface FindingDiscoveredData {
  finding_id: string
  title: string
  vuln_class: string
  severity: string
  status: string
  engagement_id: string
  asset_id: string
}

export interface GatewayAlertData {
  alert_type: string
  host: string
  detail: string
  metric_value: number | null
  checkpoint_node_id: string | null
  runner_id: string | null
}

export interface EngagementStatusData {
  status: EngagementStatus
  terminal_reason: string | null
  branch: string | null
}

export interface EngagementEventDataMap {
  'checkpoint.created': CheckpointOut
  'traffic.telemetry': TrafficTelemetryData
  'tool.output.chunk': ToolOutputChunkData
  'finding.discovered': FindingDiscoveredData
  'gateway.alert': GatewayAlertData
  'engagement.status': EngagementStatusData
}

export type EngagementEventType = keyof EngagementEventDataMap

export type EngagementEventOf<K extends EngagementEventType> = {
  id: string
  type: K
  engagement_id: string
  timestamp: string
  data: EngagementEventDataMap[K]
}

export type EngagementEvent = {
  [K in EngagementEventType]: EngagementEventOf<K>
}[EngagementEventType]

export const ENGAGEMENT_EVENT_TYPES: readonly EngagementEventType[] = [
  'checkpoint.created',
  'traffic.telemetry',
  'tool.output.chunk',
  'finding.discovered',
  'gateway.alert',
  'engagement.status',
]

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asString(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}

function asNullableString(value: unknown): string | null {
  return typeof value === 'string' ? value : null
}

function asNumber(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

function asNullableNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function isEventType(value: unknown): value is EngagementEventType {
  return typeof value === 'string' && (ENGAGEMENT_EVENT_TYPES as readonly string[]).includes(value)
}

function parseCheckpointData(
  data: Record<string, unknown>,
  engagementId: string,
  timestamp: string,
): CheckpointOut | null {
  const id = asString(data.id)
  if (!id) {
    return null
  }
  const rawNodeType = data.node_type
  const nodeType: CheckpointNodeType = isCheckpointNodeType(rawNodeType) ? rawNodeType : 'PLAN'
  return {
    id,
    engagement_id: asString(data.engagement_id, engagementId),
    parent_id: asNullableString(data.parent_id),
    branch_name: asString(data.branch_name, 'main'),
    node_type: nodeType,
    state_snapshot: isRecord(data.state_snapshot) ? data.state_snapshot : {},
    payload: isRecord(data.payload) ? data.payload : {},
    created_at: asString(data.created_at, timestamp),
  }
}

function parseTrafficData(data: Record<string, unknown>): TrafficTelemetryData {
  return {
    method: asString(data.method, 'GET').toUpperCase(),
    url: asString(data.url),
    status_code: asNumber(data.status_code),
    latency_ms: asNumber(data.latency_ms),
    response_bytes: asNumber(data.response_bytes),
    block_reason: asNullableString(data.block_reason),
    evidence_sha256: asNullableString(data.evidence_sha256),
    checkpoint_node_id: asNullableString(data.checkpoint_node_id),
  }
}

function parseToolChunkData(data: Record<string, unknown>): ToolOutputChunkData {
  return {
    task_id: asString(data.task_id, 'task'),
    stream: asString(data.stream, 'stdout'),
    text: asString(data.text),
    seq: asNumber(data.seq),
  }
}

function parseFindingData(
  data: Record<string, unknown>,
  engagementId: string,
): FindingDiscoveredData {
  return {
    finding_id: asString(data.finding_id),
    title: asString(data.title, '未命名漏洞'),
    vuln_class: asString(data.vuln_class),
    severity: asString(data.severity, 'INFO'),
    status: asString(data.status, 'TRIAGING'),
    engagement_id: asString(data.engagement_id, engagementId),
    asset_id: asString(data.asset_id),
  }
}

function parseAlertData(data: Record<string, unknown>): GatewayAlertData {
  return {
    alert_type: asString(data.alert_type, 'UNKNOWN'),
    host: asString(data.host),
    detail: asString(data.detail),
    metric_value: asNullableNumber(data.metric_value),
    checkpoint_node_id: asNullableString(data.checkpoint_node_id),
    runner_id: asNullableString(data.runner_id),
  }
}

function parseStatusData(data: Record<string, unknown>): EngagementStatusData | null {
  const raw = data.status
  if (!isEngagementStatus(raw)) {
    return null
  }
  return {
    status: raw,
    terminal_reason: asNullableString(data.terminal_reason),
    branch: asNullableString(data.branch),
  }
}

/**
 * Parse the JSON payload of a single SSE frame into a typed engagement event.
 * Unknown event types and malformed payloads return `null` (ignored by callers).
 */
export function parseEngagementEvent(
  rawData: string,
  frameEvent?: string,
  frameId?: string | null,
): EngagementEvent | null {
  let parsed: unknown
  try {
    parsed = JSON.parse(rawData)
  } catch {
    return null
  }
  if (!isRecord(parsed)) {
    return null
  }
  const declared = parsed.type ?? frameEvent
  if (!isEventType(declared)) {
    return null
  }
  const id = asString(parsed.id) || asString(frameId ?? '')
  if (!id) {
    return null
  }
  const engagementId = asString(parsed.engagement_id)
  const timestamp = asString(parsed.timestamp, new Date().toISOString())
  const data = isRecord(parsed.data) ? parsed.data : {}
  const base = { id, engagement_id: engagementId, timestamp }

  switch (declared) {
    case 'checkpoint.created': {
      const checkpoint = parseCheckpointData(data, engagementId, timestamp)
      return checkpoint ? { ...base, type: declared, data: checkpoint } : null
    }
    case 'traffic.telemetry':
      return { ...base, type: declared, data: parseTrafficData(data) }
    case 'tool.output.chunk':
      return { ...base, type: declared, data: parseToolChunkData(data) }
    case 'finding.discovered':
      return { ...base, type: declared, data: parseFindingData(data, engagementId) }
    case 'gateway.alert':
      return { ...base, type: declared, data: parseAlertData(data) }
    case 'engagement.status': {
      const status = parseStatusData(data)
      return status ? { ...base, type: declared, data: status } : null
    }
    default:
      return null
  }
}
