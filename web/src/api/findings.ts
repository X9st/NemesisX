import { apiFetch } from '@/api/http'
import type { FindingOut, RetestOut, RetestRequest } from '@/api/types'
import type { FindingStatus } from '@/lib/enums'

export interface FindingFilters {
  engagement_id?: string
  status?: string
  severity?: string
}

export function listFindings(
  workspaceId: string,
  filters: FindingFilters = {},
): Promise<FindingOut[]> {
  return apiFetch<FindingOut[]>(`/workspaces/${workspaceId}/findings`, {
    query: {
      engagement_id: filters.engagement_id,
      status: filters.status,
      severity: filters.severity,
    },
  })
}

export function updateFindingStatus(
  findingId: string,
  status: FindingStatus,
): Promise<FindingOut> {
  return apiFetch<FindingOut>(`/findings/${findingId}/status`, {
    method: 'PATCH',
    body: { status },
  })
}

export function listRetests(findingId: string): Promise<RetestOut[]> {
  return apiFetch<RetestOut[]>(`/findings/${findingId}/retests`)
}

export function createRetest(findingId: string, body: RetestRequest): Promise<RetestOut> {
  return apiFetch<RetestOut>(`/findings/${findingId}/retests`, { method: 'POST', body })
}
