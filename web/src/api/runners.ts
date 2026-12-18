import { apiFetch } from '@/api/http'
import type { RunnerOut, RunnerTokenOut, RunnerTokenRequest } from '@/api/types'

export function listRunners(workspaceId: string): Promise<RunnerOut[]> {
  return apiFetch<RunnerOut[]>(`/workspaces/${workspaceId}/runners`)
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
