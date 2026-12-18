import { parseEngagementEvent, type EngagementEvent } from '@/lib/eventTypes'
import { SseParser, type SseFrame } from '@/lib/sse'

export type EventStreamState = 'connecting' | 'live' | 'reconnecting'

export interface EventStreamOptions {
  url: string
  signal: AbortSignal
  getToken: () => string | null
  getLastEventId: () => string | null
  onEvent: (event: EngagementEvent) => void
  onState?: (state: EventStreamState) => void
  fetchImpl?: typeof fetch
  baseDelayMs?: number
  maxDelayMs?: number
  /** Stop reconnecting after this many consecutive failures (tests / teardown). */
  maxRetries?: number
}

export function buildStreamUrl(baseUrl: string, lastEventId: string | null): string {
  if (!lastEventId) {
    return baseUrl
  }
  const separator = baseUrl.includes('?') ? '&' : '?'
  return `${baseUrl}${separator}last_event_id=${encodeURIComponent(lastEventId)}`
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve()
      return
    }
    const finish = (): void => {
      clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
    const timer = setTimeout(finish, ms)
    signal.addEventListener('abort', finish, { once: true })
  })
}

function dispatchFrame(frame: SseFrame, onEvent: (event: EngagementEvent) => void): void {
  const event = parseEngagementEvent(frame.data, frame.event ?? undefined, frame.id)
  if (event) {
    onEvent(event)
  }
}

/**
 * Consume an SSE endpoint through `fetch()` (so the Bearer token can be sent),
 * parsing incremental frames and reconnecting with `Last-Event-ID` plus
 * exponential backoff capped at 15 seconds. Resolves once `signal` aborts or
 * `maxRetries` is exceeded.
 */
export async function runEventStream(options: EventStreamOptions): Promise<void> {
  const { url, signal, getToken, getLastEventId, onEvent, onState } = options
  const fetchImpl = options.fetchImpl ?? fetch
  const baseDelayMs = options.baseDelayMs ?? 1_000
  const maxDelayMs = options.maxDelayMs ?? 15_000
  let attempt = 0
  let reconnects = 0

  while (!signal.aborted) {
    const headers: Record<string, string> = { Accept: 'text/event-stream' }
    const token = getToken()
    if (token) {
      headers.Authorization = `Bearer ${token}`
    }
    const lastEventId = getLastEventId()
    if (lastEventId) {
      headers['Last-Event-ID'] = lastEventId
    }
    onState?.(attempt === 0 ? 'connecting' : 'reconnecting')

    try {
      const response = await fetchImpl(buildStreamUrl(url, lastEventId), {
        method: 'GET',
        headers,
        signal,
        cache: 'no-store',
      })
      if (!response.ok || !response.body) {
        throw new Error(`SSE endpoint returned HTTP ${response.status}`)
      }
      onState?.('live')
      attempt = 0
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      const parser = new SseParser()
      for (;;) {
        const { done, value } = await reader.read()
        if (done) {
          break
        }
        if (value) {
          const chunk = decoder.decode(value, { stream: true })
          for (const frame of parser.push(chunk)) {
            dispatchFrame(frame, onEvent)
          }
        }
      }
      for (const frame of parser.flush()) {
        dispatchFrame(frame, onEvent)
      }
    } catch {
      if (signal.aborted) {
        return
      }
    }

    if (signal.aborted) {
      return
    }
    reconnects += 1
    if (options.maxRetries !== undefined && reconnects > options.maxRetries) {
      return
    }
    attempt += 1
    onState?.('reconnecting')
    await sleep(Math.min(maxDelayMs, baseDelayMs * 2 ** (attempt - 1)), signal)
  }
}
