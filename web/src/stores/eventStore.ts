import { create } from 'zustand'

import type { CheckpointOut } from '@/api/types'
import type {
  EngagementEvent,
  EngagementStatusData,
  FindingDiscoveredData,
  GatewayAlertData,
  ToolOutputChunkData,
  TrafficTelemetryData,
} from '@/lib/eventTypes'

export const MAX_TRAFFIC_EVENTS = 2000
export const MAX_TERMINAL_CHUNKS = 2000
export const MAX_ALERTS = 50

export type ConnectionState = 'idle' | 'connecting' | 'live' | 'reconnecting'

export interface TrafficEntry extends TrafficTelemetryData {
  eventId: string
  timestamp: string
}

export interface TerminalEntry extends ToolOutputChunkData {
  eventId: string
  timestamp: string
}

export interface AlertEntry extends GatewayAlertData {
  eventId: string
  timestamp: string
}

export interface FindingEventEntry extends FindingDiscoveredData {
  eventId: string
  timestamp: string
}

interface EventState {
  engagementId: string | null
  lastEventId: string | null
  connection: ConnectionState
  checkpoints: CheckpointOut[]
  traffic: TrafficEntry[]
  terminal: TerminalEntry[]
  alerts: AlertEntry[]
  findings: FindingEventEntry[]
  statusEvent: EngagementStatusData | null
  reset: (engagementId: string | null) => void
  setConnection: (connection: ConnectionState) => void
  setLastEventId: (id: string | null) => void
  applyEvent: (event: EngagementEvent) => void
  dismissAlert: (eventId: string) => void
  clearTraffic: () => void
  clearTerminal: () => void
}

const INITIAL = {
  engagementId: null as string | null,
  lastEventId: null as string | null,
  connection: 'idle' as ConnectionState,
  checkpoints: [] as CheckpointOut[],
  traffic: [] as TrafficEntry[],
  terminal: [] as TerminalEntry[],
  alerts: [] as AlertEntry[],
  findings: [] as FindingEventEntry[],
  statusEvent: null as EngagementStatusData | null,
}

export const useEventStore = create<EventState>((set) => ({
  ...INITIAL,
  reset: (engagementId) =>
    set({
      ...INITIAL,
      engagementId,
      connection: engagementId ? 'connecting' : 'idle',
    }),
  setConnection: (connection) => set({ connection }),
  setLastEventId: (lastEventId) => set({ lastEventId }),
  dismissAlert: (eventId) =>
    set((state) => ({ alerts: state.alerts.filter((alert) => alert.eventId !== eventId) })),
  clearTraffic: () => set({ traffic: [] }),
  clearTerminal: () => set({ terminal: [] }),
  applyEvent: (event) =>
    set((state) => {
      if (state.engagementId !== null && event.engagement_id !== state.engagementId) {
        return state
      }
      const lastEventId = event.id || state.lastEventId
      switch (event.type) {
        case 'checkpoint.created': {
          const incoming = event.data
          const exists = state.checkpoints.some((item) => item.id === incoming.id)
          const checkpoints = exists
            ? state.checkpoints.map((item) =>
                item.id === incoming.id ? { ...item, ...incoming } : item,
              )
            : [...state.checkpoints, incoming]
          return { lastEventId, checkpoints }
        }
        case 'traffic.telemetry': {
          const entry: TrafficEntry = {
            ...event.data,
            eventId: event.id,
            timestamp: event.timestamp,
          }
          return {
            lastEventId,
            traffic: [...state.traffic, entry].slice(-MAX_TRAFFIC_EVENTS),
          }
        }
        case 'tool.output.chunk': {
          const entry: TerminalEntry = {
            ...event.data,
            eventId: event.id,
            timestamp: event.timestamp,
          }
          return {
            lastEventId,
            terminal: [...state.terminal, entry].slice(-MAX_TERMINAL_CHUNKS),
          }
        }
        case 'finding.discovered': {
          const entry: FindingEventEntry = {
            ...event.data,
            eventId: event.id,
            timestamp: event.timestamp,
          }
          const withoutDuplicate = state.findings.filter(
            (item) => item.finding_id !== entry.finding_id,
          )
          return { lastEventId, findings: [...withoutDuplicate, entry].slice(-200) }
        }
        case 'gateway.alert': {
          const entry: AlertEntry = {
            ...event.data,
            eventId: event.id,
            timestamp: event.timestamp,
          }
          return { lastEventId, alerts: [...state.alerts, entry].slice(-MAX_ALERTS) }
        }
        case 'engagement.status':
          return { lastEventId, statusEvent: event.data }
        default:
          return { lastEventId }
      }
    }),
}))
