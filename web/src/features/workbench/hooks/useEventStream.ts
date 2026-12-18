import { useEffect } from 'react'

import { severityLabel } from '@/lib/findingStatus'
import { runEventStream } from '@/lib/eventStream'
import { useAuthStore } from '@/stores/authStore'
import { useEventStore, type ConnectionState } from '@/stores/eventStore'
import { toast } from '@/stores/toastStore'

/**
 * Subscribe to `GET /api/v1/engagements/{eid}/events` via fetch streaming.
 * Dispatches frames into the event store, reconnects with Last-Event-ID and
 * aborts on unmount / engagement switch.
 */
export function useEventStream(engagementId: string | undefined): ConnectionState {
  const connection = useEventStore((state) => state.connection)

  useEffect(() => {
    if (!engagementId) {
      return undefined
    }
    if (!useAuthStore.getState().token) {
      return undefined
    }
    useEventStore.getState().reset(engagementId)
    const controller = new AbortController()
    void runEventStream({
      url: `/api/v1/engagements/${engagementId}/events`,
      signal: controller.signal,
      getToken: () => useAuthStore.getState().token,
      getLastEventId: () => useEventStore.getState().lastEventId,
      onState: (state) => {
        if (!controller.signal.aborted) {
          useEventStore.getState().setConnection(state)
        }
      },
      onEvent: (event) => {
        useEventStore.getState().applyEvent(event)
        if (event.type === 'finding.discovered') {
          toast.error(`发现漏洞：${event.data.title}（${severityLabel(event.data.severity)}）`)
        }
      },
    })
    return () => {
      controller.abort()
      useEventStore.getState().setConnection('idle')
    }
  }, [engagementId])

  return connection
}
