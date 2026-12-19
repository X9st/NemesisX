import { apiFetch } from '@/api/http'
import type { PlaybookOut, PlaybookUpdateRequest } from '@/api/types'

export function listPlaybooks(workspaceId: string): Promise<PlaybookOut[]> {
  return apiFetch<PlaybookOut[]>(`/workspaces/${workspaceId}/playbooks`)
}

export function getPlaybook(playbookId: string): Promise<PlaybookOut> {
  return apiFetch<PlaybookOut>(`/playbooks/${playbookId}`)
}

export function updatePlaybook(
  playbookId: string,
  body: PlaybookUpdateRequest,
): Promise<PlaybookOut> {
  return apiFetch<PlaybookOut>(`/playbooks/${playbookId}`, { method: 'PUT', body })
}

export function deletePlaybook(playbookId: string): Promise<void> {
  return apiFetch<void>(`/playbooks/${playbookId}`, { method: 'DELETE' })
}
