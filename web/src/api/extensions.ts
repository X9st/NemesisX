import { apiFetch } from '@/api/http'
import type {
  BuiltinToolOut,
  BuiltinToolUpdate,
  CustomToolCreate,
  CustomToolOut,
  CustomToolUpdate,
  McpServerCreate,
  McpServerOut,
  McpServerUpdate,
  SkillCreate,
  SkillOut,
  SkillUpdate,
} from '@/api/types'

// --- Skills ---------------------------------------------------------------

export function listSkills(workspaceId: string): Promise<SkillOut[]> {
  return apiFetch<SkillOut[]>(`/workspaces/${workspaceId}/skills`)
}

export function createSkill(workspaceId: string, body: SkillCreate): Promise<SkillOut> {
  return apiFetch<SkillOut>(`/workspaces/${workspaceId}/skills`, { method: 'POST', body })
}

export function updateSkill(
  workspaceId: string,
  skillId: string,
  body: SkillUpdate,
): Promise<SkillOut> {
  return apiFetch<SkillOut>(`/workspaces/${workspaceId}/skills/${skillId}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteSkill(workspaceId: string, skillId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}/skills/${skillId}`, { method: 'DELETE' })
}

export function importSkill(workspaceId: string, file: File): Promise<SkillOut> {
  const form = new FormData()
  form.append('file', file)
  return apiFetch<SkillOut>(`/workspaces/${workspaceId}/skills/import`, {
    method: 'POST',
    rawBody: form,
    timeoutMs: 60_000,
  })
}

// --- MCP servers ----------------------------------------------------------

export function listMcpServers(workspaceId: string): Promise<McpServerOut[]> {
  return apiFetch<McpServerOut[]>(`/workspaces/${workspaceId}/mcp-servers`)
}

export function createMcpServer(
  workspaceId: string,
  body: McpServerCreate,
): Promise<McpServerOut> {
  return apiFetch<McpServerOut>(`/workspaces/${workspaceId}/mcp-servers`, {
    method: 'POST',
    body,
  })
}

export function updateMcpServer(
  workspaceId: string,
  serverId: string,
  body: McpServerUpdate,
): Promise<McpServerOut> {
  return apiFetch<McpServerOut>(`/workspaces/${workspaceId}/mcp-servers/${serverId}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteMcpServer(workspaceId: string, serverId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}/mcp-servers/${serverId}`, {
    method: 'DELETE',
  })
}

export function syncMcpServer(
  workspaceId: string,
  serverId: string,
): Promise<McpServerOut> {
  return apiFetch<McpServerOut>(
    `/workspaces/${workspaceId}/mcp-servers/${serverId}/sync`,
    { method: 'POST', timeoutMs: 60_000 },
  )
}

// --- Custom sandbox tools -------------------------------------------------

export function listCustomTools(workspaceId: string): Promise<CustomToolOut[]> {
  return apiFetch<CustomToolOut[]>(`/workspaces/${workspaceId}/custom-tools`)
}

export function createCustomTool(
  workspaceId: string,
  body: CustomToolCreate,
): Promise<CustomToolOut> {
  return apiFetch<CustomToolOut>(`/workspaces/${workspaceId}/custom-tools`, {
    method: 'POST',
    body,
  })
}

export function updateCustomTool(
  workspaceId: string,
  toolId: string,
  body: CustomToolUpdate,
): Promise<CustomToolOut> {
  return apiFetch<CustomToolOut>(`/workspaces/${workspaceId}/custom-tools/${toolId}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteCustomTool(workspaceId: string, toolId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}/custom-tools/${toolId}`, {
    method: 'DELETE',
  })
}

// --- Built-in tools -------------------------------------------------------

export function listBuiltinTools(workspaceId: string): Promise<BuiltinToolOut[]> {
  return apiFetch<BuiltinToolOut[]>(`/workspaces/${workspaceId}/builtin-tools`)
}

export function updateBuiltinTool(
  workspaceId: string,
  toolName: string,
  body: BuiltinToolUpdate,
): Promise<BuiltinToolOut> {
  return apiFetch<BuiltinToolOut>(
    `/workspaces/${workspaceId}/builtin-tools/${encodeURIComponent(toolName)}`,
    { method: 'PATCH', body },
  )
}

export function resetBuiltinTool(
  workspaceId: string,
  toolName: string,
): Promise<BuiltinToolOut> {
  return apiFetch<BuiltinToolOut>(
    `/workspaces/${workspaceId}/builtin-tools/${encodeURIComponent(toolName)}`,
    { method: 'DELETE' },
  )
}
