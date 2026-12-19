import { apiFetch } from '@/api/http'
import type {
  AuditLogOut,
  LlmEndpointCreate,
  LlmEndpointOut,
  LlmEndpointProbeOut,
  LlmEndpointProbeRequest,
  LlmEndpointUpdate,
  NotificationChannelCreate,
  NotificationChannelOut,
  NotificationChannelUpdate,
  NotificationTestRequest,
  NotificationTestResult,
  SecretCreate,
  SecretOut,
  SecretRevealOut,
  SecretUpdate,
} from '@/api/types'

// --- Secret vault ---------------------------------------------------------

export function listSecrets(workspaceId: string): Promise<SecretOut[]> {
  return apiFetch<SecretOut[]>(`/workspaces/${workspaceId}/secrets`)
}

export function createSecret(workspaceId: string, body: SecretCreate): Promise<SecretOut> {
  return apiFetch<SecretOut>(`/workspaces/${workspaceId}/secrets`, { method: 'POST', body })
}

export function revealSecret(workspaceId: string, secretId: string): Promise<SecretRevealOut> {
  return apiFetch<SecretRevealOut>(`/workspaces/${workspaceId}/secrets/${secretId}/reveal`, {
    method: 'POST',
  })
}

export function updateSecret(
  workspaceId: string,
  secretId: string,
  body: SecretUpdate,
): Promise<SecretOut> {
  return apiFetch<SecretOut>(`/workspaces/${workspaceId}/secrets/${secretId}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteSecret(workspaceId: string, secretId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}/secrets/${secretId}`, { method: 'DELETE' })
}

// --- LLM routing pool -----------------------------------------------------

export function listLlmEndpoints(workspaceId: string): Promise<LlmEndpointOut[]> {
  return apiFetch<LlmEndpointOut[]>(`/workspaces/${workspaceId}/llm-endpoints`)
}

export function createLlmEndpoint(
  workspaceId: string,
  body: LlmEndpointCreate,
): Promise<LlmEndpointOut> {
  return apiFetch<LlmEndpointOut>(`/workspaces/${workspaceId}/llm-endpoints`, {
    method: 'POST',
    body,
  })
}

export function updateLlmEndpoint(
  endpointId: string,
  body: LlmEndpointUpdate,
): Promise<LlmEndpointOut> {
  return apiFetch<LlmEndpointOut>(`/llm-endpoints/${endpointId}`, { method: 'PATCH', body })
}

export function deleteLlmEndpoint(endpointId: string): Promise<void> {
  return apiFetch<void>(`/llm-endpoints/${endpointId}`, { method: 'DELETE' })
}

export function testLlmEndpointDraft(
  workspaceId: string,
  body: LlmEndpointProbeRequest,
): Promise<LlmEndpointProbeOut> {
  return apiFetch<LlmEndpointProbeOut>(`/workspaces/${workspaceId}/llm-endpoints/test`, {
    method: 'POST',
    body,
  })
}

export function testLlmEndpoint(endpointId: string): Promise<LlmEndpointProbeOut> {
  return apiFetch<LlmEndpointProbeOut>(`/llm-endpoints/${endpointId}/test`, { method: 'POST' })
}

// --- Notification channels ------------------------------------------------

export function listChannels(workspaceId: string): Promise<NotificationChannelOut[]> {
  return apiFetch<NotificationChannelOut[]>(`/workspaces/${workspaceId}/notification-channels`)
}

export function createChannel(
  workspaceId: string,
  body: NotificationChannelCreate,
): Promise<NotificationChannelOut> {
  return apiFetch<NotificationChannelOut>(`/workspaces/${workspaceId}/notification-channels`, {
    method: 'POST',
    body,
  })
}

export function updateChannel(
  channelId: string,
  body: NotificationChannelUpdate,
): Promise<NotificationChannelOut> {
  return apiFetch<NotificationChannelOut>(`/notification-channels/${channelId}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteChannel(channelId: string): Promise<void> {
  return apiFetch<void>(`/notification-channels/${channelId}`, { method: 'DELETE' })
}

export function testChannel(
  channelId: string,
  body: NotificationTestRequest = {},
): Promise<NotificationTestResult> {
  return apiFetch<NotificationTestResult>(`/notification-channels/${channelId}/test`, {
    method: 'POST',
    body,
  })
}

// --- Audit logs -----------------------------------------------------------

export function listAuditLogs(
  workspaceId: string,
  params: { limit?: number; offset?: number } = {},
): Promise<AuditLogOut[]> {
  return apiFetch<AuditLogOut[]>(`/workspaces/${workspaceId}/audit-logs`, {
    query: { limit: params.limit, offset: params.offset },
  })
}
