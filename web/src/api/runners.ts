import { apiFetch } from '@/api/http'
import type { RunnerOut, RunnerTokenOut, RunnerTokenRequest, RunnerUpdate } from '@/api/types'

export function listRunners(workspaceId: string): Promise<RunnerOut[]> {
  return apiFetch<RunnerOut[]>(`/workspaces/${workspaceId}/runners`)
}

export function updateRunner(runnerId: string, body: RunnerUpdate): Promise<RunnerOut> {
  return apiFetch<RunnerOut>(`/runners/${runnerId}`, { method: 'PATCH', body })
}

export function deleteRunner(runnerId: string): Promise<void> {
  return apiFetch<void>(`/runners/${runnerId}`, { method: 'DELETE' })
}

export function createRunnerToken(
  workspaceId: string,
  body: RunnerTokenRequest,
): Promise<RunnerTokenOut> {
  return apiFetch<RunnerTokenOut>(`/workspaces/${workspaceId}/runner-tokens`, {
    method: 'POST',
    body,
  })
}
