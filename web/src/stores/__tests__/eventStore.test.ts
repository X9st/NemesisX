import { beforeEach, describe, expect, it } from 'vitest'

import type { CheckpointOut } from '@/api/types'
import type { EngagementEvent } from '@/lib/eventTypes'
import { parseEngagementEvent } from '@/lib/eventTypes'
import { MAX_TRAFFIC_EVENTS, useEventStore } from '@/stores/eventStore'
import { makeCheckpoint } from '@/test/fixtures'

const ENG = 'eng-1'
const TS = '2025-01-01T00:00:00Z'

function checkpointEvent(id: string, checkpoint: CheckpointOut): EngagementEvent {
  return { id, type: 'checkpoint.created', engagement_id: ENG, timestamp: TS, data: checkpoint }
}

function trafficEvent(id: string, statusCode = 200): EngagementEvent {
  return {
    id,
    type: 'traffic.telemetry',
    engagement_id: ENG,
    timestamp: TS,
    data: {
      method: 'GET',
      url: `https://target.example/api/${id}`,
      status_code: statusCode,
      latency_ms: 12,
      response_bytes: 128,
      block_reason: null,
      evidence_sha256: null,
      checkpoint_node_id: null,
    },
  }
}

function chunkEvent(id: string): EngagementEvent {
  return {
    id,
    type: 'tool.output.chunk',
    engagement_id: ENG,
    timestamp: TS,
    data: { task_id: 'task-1', stream: 'stdout', text: `line ${id}`, seq: 1 },
  }
}

function findingEvent(id: string): EngagementEvent {
  return {
    id,
    type: 'finding.discovered',
    engagement_id: ENG,
    timestamp: TS,
    data: {
      finding_id: 'finding-1',
      title: 'SQL 注入',
      vuln_class: 'SQLI',
      severity: 'HIGH',
      status: 'TRIAGING',
      engagement_id: ENG,
      asset_id: 'asset-1',
    },
  }
}

function alertEvent(id: string): EngagementEvent {
  return {
    id,
    type: 'gateway.alert',
    engagement_id: ENG,
    timestamp: TS,
    data: {
      alert_type: 'WAF_DETECTED',
      host: 'target.example',
      detail: '检测到 WAF 拦截',
      metric_value: 3,
      checkpoint_node_id: null,
      runner_id: 'runner-1',
    },
  }
}

function statusEvent(id: string): EngagementEvent {
  return {
    id,
    type: 'engagement.status',
    engagement_id: ENG,
    timestamp: TS,
    data: { status: 'PAUSED', terminal_reason: 'STALLED', branch: 'main' },
  }
}

beforeEach(() => {
  useEventStore.getState().reset(ENG)
})

describe('eventStore', () => {
  it('应用全部 6 类事件并更新 lastEventId', () => {
    const store = useEventStore.getState()
    const checkpoint = makeCheckpoint({ id: 'cp-1' })
    store.applyEvent(checkpointEvent('1', checkpoint))
    store.applyEvent(trafficEvent('2'))
    store.applyEvent(chunkEvent('3'))
    store.applyEvent(findingEvent('4'))
    store.applyEvent(alertEvent('5'))
    store.applyEvent(statusEvent('6'))

    const state = useEventStore.getState()
    expect(state.checkpoints).toHaveLength(1)
    expect(state.checkpoints[0].id).toBe('cp-1')
    expect(state.traffic).toHaveLength(1)
    expect(state.traffic[0].url).toBe('https://target.example/api/2')
    expect(state.traffic[0].eventId).toBe('2')
    expect(state.terminal).toHaveLength(1)
    expect(state.terminal[0].text).toBe('line 3')
    expect(state.findings).toHaveLength(1)
    expect(state.findings[0].title).toBe('SQL 注入')
    expect(state.alerts).toHaveLength(1)
    expect(state.alerts[0].alert_type).toBe('WAF_DETECTED')
    expect(state.statusEvent?.status).toBe('PAUSED')
    expect(state.statusEvent?.terminal_reason).toBe('STALLED')
    expect(state.lastEventId).toBe('6')
  })

  it('流量缓冲区超过上限时裁剪最旧记录', () => {
    const store = useEventStore.getState()
    for (let index = 1; index <= MAX_TRAFFIC_EVENTS + 5; index += 1) {
      store.applyEvent(trafficEvent(`t-${index}`))
    }
    const traffic = useEventStore.getState().traffic
    expect(traffic).toHaveLength(MAX_TRAFFIC_EVENTS)
    expect(traffic[0].eventId).toBe('t-6')
    expect(traffic[traffic.length - 1].eventId).toBe(`t-${MAX_TRAFFIC_EVENTS + 5}`)
  })

  it('检查点按 id 去重并合并更新字段', () => {
    const store = useEventStore.getState()
    store.applyEvent(checkpointEvent('1', makeCheckpoint({ id: 'cp-1', branch_name: 'main' })))
    store.applyEvent(checkpointEvent('2', makeCheckpoint({ id: 'cp-1', branch_name: 'bypass' })))
    store.applyEvent(checkpointEvent('3', makeCheckpoint({ id: 'cp-2', parent_id: 'cp-1' })))

    const checkpoints = useEventStore.getState().checkpoints
    expect(checkpoints).toHaveLength(2)
    expect(checkpoints.find((item) => item.id === 'cp-1')?.branch_name).toBe('bypass')
  })

  it('reset 后 lastEventId 归零，setLastEventId 可恢复游标用于重连', () => {
    const store = useEventStore.getState()
    store.applyEvent(trafficEvent('42'))
    expect(useEventStore.getState().lastEventId).toBe('42')

    store.setLastEventId(null)
    expect(useEventStore.getState().lastEventId).toBeNull()

    store.setLastEventId('42')
    expect(useEventStore.getState().lastEventId).toBe('42')

    store.reset(ENG)
    expect(useEventStore.getState().lastEventId).toBeNull()
    expect(useEventStore.getState().traffic).toHaveLength(0)
  })

  it('忽略未知事件类型与非法载荷', () => {
    expect(parseEngagementEvent('{"id":"9","type":"unknown.event","data":{}}')).toBeNull()
    expect(parseEngagementEvent('not-json')).toBeNull()
    expect(parseEngagementEvent('{"id":"9","type":"engagement.status","data":{"status":"BOGUS"}}')).toBeNull()
  })

  it('忽略其他渗透任务的事件', () => {
    const store = useEventStore.getState()
    store.applyEvent({ ...trafficEvent('99'), engagement_id: 'other-eng' })
    expect(useEventStore.getState().traffic).toHaveLength(0)
  })

  it('gateway.alert 可按 eventId 关闭', () => {
    const store = useEventStore.getState()
    store.applyEvent(alertEvent('5'))
    store.applyEvent(alertEvent('6'))
    useEventStore.getState().dismissAlert('5')
    const alerts = useEventStore.getState().alerts
    expect(alerts).toHaveLength(1)
    expect(alerts[0].eventId).toBe('6')
  })
})
