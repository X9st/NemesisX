import { apiFetch, apiFetchRaw } from '@/api/http'
import type {
  CheckpointOut,
  EngagementAttachmentOut,
  EngagementConstraintCreate,
  EngagementConstraintOut,
  EngagementConstraintUpdate,
  EngagementControlRequest,
  EngagementCreate,
  EngagementDeleteOptions,
  EngagementGoalCreate,
  EngagementGoalOut,
  EngagementGoalUpdate,
  EngagementInterventionRequest,
  EngagementOut,
  EngagementScopeRuleCreate,
  EngagementScopeRuleOut,
  EngagementScopeRuleUpdate,
  EngagementUpdate,
  ExplorationBranchOut,
  ForkRequest,
  ForkResponse,
  ReplayRequest,
  ReplayResult,
  RestoreResult,
  SideQuestionOut,
  SideQuestionRequest,
} from '@/api/types'
import { triggerBlobDownload } from '@/lib/download'

export function listEngagements(workspaceId: string): Promise<EngagementOut[]> {
  return apiFetch<EngagementOut[]>(`/workspaces/${workspaceId}/engagements`)
}

export function createEngagement(
  workspaceId: string,
  body: EngagementCreate,
): Promise<EngagementOut> {
  return apiFetch<EngagementOut>(`/workspaces/${workspaceId}/engagements`, {
    method: 'POST',
    body,
  })
}

export function getEngagement(engagementId: string): Promise<EngagementOut> {
  return apiFetch<EngagementOut>(`/engagements/${engagementId}`)
}

export function updateEngagement(
  engagementId: string,
  body: EngagementUpdate,
): Promise<EngagementOut> {
  return apiFetch<EngagementOut>(`/engagements/${engagementId}`, { method: 'PATCH', body })
}

export function deleteEngagement(
  engagementId: string,
  options?: EngagementDeleteOptions,
): Promise<void> {
  return apiFetch<void>(`/engagements/${engagementId}`, {
    method: 'DELETE',
    ...(options ? { body: options } : {}),
  })
}

export function controlEngagement(
  engagementId: string,
  action: EngagementControlRequest['action'],
  options?: { tokenBudget?: number },
): Promise<EngagementOut> {
  const body: EngagementControlRequest = { action }
  if (options?.tokenBudget !== undefined) {
    body.token_budget = options.tokenBudget
  }
  return apiFetch<EngagementOut>(`/engagements/${engagementId}/control`, {
    method: 'POST',
    body,
  })
}

export function listExplorationBranches(
  engagementId: string,
): Promise<ExplorationBranchOut[]> {
  return apiFetch<ExplorationBranchOut[]>(`/engagements/${engagementId}/branches`)
}

export function listEngagementGoals(engagementId: string): Promise<EngagementGoalOut[]> {
  return apiFetch<EngagementGoalOut[]>(`/engagements/${engagementId}/goals`)
}

export function createEngagementGoal(
  engagementId: string,
  body: EngagementGoalCreate,
): Promise<EngagementGoalOut> {
  return apiFetch<EngagementGoalOut>(`/engagements/${engagementId}/goals`, {
    method: 'POST',
    body,
  })
}

export function updateEngagementGoal(
  engagementId: string,
  goalId: string,
  body: EngagementGoalUpdate,
): Promise<EngagementGoalOut> {
  return apiFetch<EngagementGoalOut>(`/engagements/${engagementId}/goals/${goalId}`, {
    method: 'PATCH',
    body,
  })
}

export function deleteEngagementGoal(engagementId: string, goalId: string): Promise<void> {
  return apiFetch<void>(`/engagements/${engagementId}/goals/${goalId}`, {
    method: 'DELETE',
  })
}

export function listEngagementConstraints(
  engagementId: string,
): Promise<EngagementConstraintOut[]> {
  return apiFetch<EngagementConstraintOut[]>(`/engagements/${engagementId}/constraints`)
}

export function createEngagementConstraint(
  engagementId: string,
  body: EngagementConstraintCreate,
): Promise<EngagementConstraintOut> {
  return apiFetch<EngagementConstraintOut>(`/engagements/${engagementId}/constraints`, {
    method: 'POST',
    body,
  })
}

export function updateEngagementConstraint(
  engagementId: string,
  constraintId: string,
  body: EngagementConstraintUpdate,
): Promise<EngagementConstraintOut> {
  return apiFetch<EngagementConstraintOut>(
    `/engagements/${engagementId}/constraints/${constraintId}`,
    { method: 'PATCH', body },
  )
}

export function deleteEngagementConstraint(
  engagementId: string,
  constraintId: string,
): Promise<void> {
  return apiFetch<void>(`/engagements/${engagementId}/constraints/${constraintId}`, {
    method: 'DELETE',
  })
}

export function listEngagementScopeRules(
  engagementId: string,
): Promise<EngagementScopeRuleOut[]> {
  return apiFetch<EngagementScopeRuleOut[]>(`/engagements/${engagementId}/scope-rules`)
}

export function createEngagementScopeRule(
  engagementId: string,
  body: EngagementScopeRuleCreate,
): Promise<EngagementScopeRuleOut> {
  return apiFetch<EngagementScopeRuleOut>(`/engagements/${engagementId}/scope-rules`, {
    method: 'POST',
    body,
  })
}

export function updateEngagementScopeRule(
  engagementId: string,
  ruleId: string,
  body: EngagementScopeRuleUpdate,
): Promise<EngagementScopeRuleOut> {
  return apiFetch<EngagementScopeRuleOut>(
    `/engagements/${engagementId}/scope-rules/${ruleId}`,
    { method: 'PATCH', body },
  )
}

export function deleteEngagementScopeRule(
  engagementId: string,
  ruleId: string,
): Promise<void> {
  return apiFetch<void>(`/engagements/${engagementId}/scope-rules/${ruleId}`, {
    method: 'DELETE',
  })
}

export function skipExplorationBranch(
  engagementId: string,
  branchName: string,
): Promise<ExplorationBranchOut> {
  return apiFetch<ExplorationBranchOut>(
    `/engagements/${engagementId}/branches/${encodeURIComponent(branchName)}/skip`,
    { method: 'POST' },
  )
}

export function uploadEngagementAttachment(
  engagementId: string,
  file: File,
): Promise<EngagementAttachmentOut> {
  const form = new FormData()
  form.append('file', file, file.name)
  // Do not set Content-Type manually: the browser adds the multipart boundary.
  return apiFetch<EngagementAttachmentOut>(`/engagements/${engagementId}/attachments`, {
    method: 'POST',
    rawBody: form,
    timeoutMs: 120_000,
  })
}

export function submitIntervention(
  engagementId: string,
  body: EngagementInterventionRequest,
): Promise<CheckpointOut> {
  return apiFetch<CheckpointOut>(`/engagements/${engagementId}/interventions`, {
    method: 'POST',
    body,
  })
}

export function listCheckpoints(engagementId: string, branch?: string): Promise<CheckpointOut[]> {
  return apiFetch<CheckpointOut[]>(`/engagements/${engagementId}/checkpoints`, {
    query: { branch },
  })
}

export function forkCheckpoint(
  engagementId: string,
  checkpointId: string,
  body: ForkRequest,
): Promise<ForkResponse> {
  return apiFetch<ForkResponse>(
    `/engagements/${engagementId}/checkpoints/${checkpointId}/fork`,
    { method: 'POST', body },
  )
}

export function listSideQuestions(engagementId: string): Promise<SideQuestionOut[]> {
  return apiFetch<SideQuestionOut[]>(`/engagements/${engagementId}/side-questions`)
}

export function createSideQuestion(
  engagementId: string,
  body: SideQuestionRequest,
): Promise<SideQuestionOut> {
  return apiFetch<SideQuestionOut>(`/engagements/${engagementId}/side-questions`, {
    method: 'POST',
    body,
  })
}

export function replayRequest(engagementId: string, body: ReplayRequest): Promise<ReplayResult> {
  return apiFetch<ReplayResult>(`/engagements/${engagementId}/replay`, { method: 'POST', body })
}

export async function fetchEngagementArchive(engagementId: string): Promise<Blob> {
  const response = await apiFetchRaw(`/engagements/${engagementId}/archive`, {
    method: 'POST',
    headers: { Accept: 'application/zip, application/json' },
  })
  return response.blob()
}

export async function downloadEngagementArchive(
  engagementId: string,
  filename: string,
): Promise<void> {
  const blob = await fetchEngagementArchive(engagementId)
  triggerBlobDownload(blob, filename.endsWith('.nmx') ? filename : `${filename}.nmx`)
}

export function restoreEngagementArchive(
  workspaceId: string,
  archive: Blob,
): Promise<RestoreResult> {
  return apiFetch<RestoreResult>(`/workspaces/${workspaceId}/archives/restore`, {
    method: 'POST',
    rawBody: archive,
    headers: { 'Content-Type': 'application/zip' },
  })
}
