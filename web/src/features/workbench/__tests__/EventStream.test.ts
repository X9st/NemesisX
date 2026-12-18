import { describe, expect, it, vi } from 'vitest'

import { buildStreamUrl, runEventStream } from '@/lib/eventStream'
import type { EngagementEvent } from '@/lib/eventTypes'

function makeStreamResponse(text: string): Response {
  const chunks = text ? [new TextEncoder().encode(text)] : []
  let index = 0
  const body = {
    getReader: () => ({
      read: async (): Promise<{ done: boolean; value?: Uint8Array }> => {
        if (index < chunks.length) {
          const value = chunks[index]
          index += 1
          return { done: false, value }
        }
        return { done: true }
      },
    }),
  }
  return { ok: true, status: 200, body } as unknown as Response
}

const checkpointPayload = {
  id: 'cp-1',
  engagement_id: 'eng-1',
  parent_id: null,
  branch_name: 'main',
  node_type: 'PLAN',
  state_snapshot: {},
  payload: {},
  created_at: '2025-01-01T00:00:00Z',
}

const SSE_TEXT = [
  'retry: 3000',
  '',
  ': keepalive',
  '',
  'id: 7',
  'event: checkpoint.created',
  `data: ${JSON.stringify({
    id: '7',
    type: 'checkpoint.created',
    engagement_id: 'eng-1',
    timestamp: '2025-01-01T00:00:01Z',
    data: checkpointPayload,
  })}`,
  '',
  '',
].join('\n')

describe('runEventStream', () => {
  it('解析 SSE 帧并在断线后携带 Last-Event-ID 重连', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(makeStreamResponse(SSE_TEXT))
      .mockResolvedValueOnce(makeStreamResponse(''))

    const events: EngagementEvent[] = []
    let lastEventId: string | null = null
    const states: string[] = []
    const controller = new AbortController()

    await runEventStream({
      url: '/api/v1/engagements/eng-1/events',
      signal: controller.signal,
      getToken: () => 'jwt-token',
      getLastEventId: () => lastEventId,
      onEvent: (event) => {
        events.push(event)
        lastEventId = event.id
      },
      onState: (state) => states.push(state),
      fetchImpl: fetchMock as unknown as typeof fetch,
      baseDelayMs: 1,
      maxDelayMs: 5,
      maxRetries: 1,
    })

    expect(events).toHaveLength(1)
    expect(events[0].type).toBe('checkpoint.created')
    expect(events[0].data).toMatchObject({ id: 'cp-1', branch_name: 'main' })

    expect(fetchMock).toHaveBeenCalledTimes(2)

    const firstUrl = fetchMock.mock.calls[0][0] as string
    const firstInit = fetchMock.mock.calls[0][1] as RequestInit
    expect(firstUrl).toBe('/api/v1/engagements/eng-1/events')
    expect((firstInit.headers as Record<string, string>).Authorization).toBe('Bearer jwt-token')

    const secondUrl = fetchMock.mock.calls[1][0] as string
    const secondInit = fetchMock.mock.calls[1][1] as RequestInit
    expect(secondUrl).toBe('/api/v1/engagements/eng-1/events?last_event_id=7')
    expect((secondInit.headers as Record<string, string>)['Last-Event-ID']).toBe('7')

    expect(states).toContain('live')
    expect(states).toContain('reconnecting')
  })

  it('abort 后停止重连', async () => {
    const controller = new AbortController()
    const fetchMock = vi.fn().mockImplementation(async () => {
      controller.abort()
      return makeStreamResponse('')
    })
    await runEventStream({
      url: '/api/v1/engagements/eng-1/events',
      signal: controller.signal,
      getToken: () => 'jwt-token',
      getLastEventId: () => null,
      onEvent: () => undefined,
      fetchImpl: fetchMock as unknown as typeof fetch,
      baseDelayMs: 1,
    })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('buildStreamUrl 拼接 last_event_id 查询参数', () => {
    expect(buildStreamUrl('/api/v1/engagements/e1/events', null)).toBe(
      '/api/v1/engagements/e1/events',
    )
    expect(buildStreamUrl('/api/v1/engagements/e1/events', '12')).toBe(
      '/api/v1/engagements/e1/events?last_event_id=12',
    )
    expect(buildStreamUrl('/api/v1/engagements/e1/events?foo=1', '12')).toBe(
      '/api/v1/engagements/e1/events?foo=1&last_event_id=12',
    )
  })
})
