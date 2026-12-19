import { apiFetch } from '@/api/http'
import type {
  MemberAdd,
  MemberOut,
  MemberUpdate,
  OverviewOut,
  WorkspaceCreate,
  WorkspaceOut,
  WorkspaceUpdate,
} from '@/api/types'

export function listWorkspaces(): Promise<WorkspaceOut[]> {
  return apiFetch<WorkspaceOut[]>('/workspaces')
}

export function createWorkspace(body: WorkspaceCreate): Promise<WorkspaceOut> {
  return apiFetch<WorkspaceOut>('/workspaces', { method: 'POST', body })
}

export function getWorkspace(workspaceId: string): Promise<WorkspaceOut> {
  return apiFetch<WorkspaceOut>(`/workspaces/${workspaceId}`)
}

export function updateWorkspace(
  workspaceId: string,
  body: WorkspaceUpdate,
): Promise<WorkspaceOut> {
  return apiFetch<WorkspaceOut>(`/workspaces/${workspaceId}`, { method: 'PATCH', body })
}

export function deleteWorkspace(workspaceId: string, confirmName: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}`, {
    method: 'DELETE',
    query: { confirm_name: confirmName },
  })
}

export function listMembers(workspaceId: string): Promise<MemberOut[]> {
  return apiFetch<MemberOut[]>(`/workspaces/${workspaceId}/members`)
}

export function addMember(workspaceId: string, body: MemberAdd): Promise<MemberOut> {
  return apiFetch<MemberOut>(`/workspaces/${workspaceId}/members`, { method: 'POST', body })
}

export function updateMember(
  workspaceId: string,
  userId: string,
  body: MemberUpdate,
): Promise<MemberOut> {
  return apiFetch<MemberOut>(`/workspaces/${workspaceId}/members/${userId}`, {
    method: 'PATCH',
    body,
  })
}

export function removeMember(workspaceId: string, userId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}/members/${userId}`, { method: 'DELETE' })
}

export function fetchOverview(workspaceId: string): Promise<OverviewOut> {
  return apiFetch<OverviewOut>(`/workspaces/${workspaceId}/overview`)
}
