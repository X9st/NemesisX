import type { Tone } from '@/components/ui/Badge'
import type {
  FindingStatus,
  RetestExecutionMode,
  RetestResult,
  Severity,
} from '@/lib/enums'

export const FINDING_STATUS_LABEL: Record<FindingStatus, string> = {
  TRIAGING: '待确认',
  CONFIRMED: '已确认',
  FALSE_POSITIVE: '误报',
  RISK_ACCEPTED: '已忽略',
  REMEDIATING: '修复中',
  FIXED: '已修复',
  REOPENED: '已复现',
}

export const FINDING_STATUS_TONE: Record<FindingStatus, Tone> = {
  TRIAGING: 'warn',
  CONFIRMED: 'danger',
  FALSE_POSITIVE: 'neutral',
  RISK_ACCEPTED: 'info',
  REMEDIATING: 'accent',
  FIXED: 'ok',
  REOPENED: 'warn',
}

/** Allowed finding status transitions (mirrors the control plane state machine). */
export const FINDING_TRANSITIONS: Record<FindingStatus, readonly FindingStatus[]> = {
  TRIAGING: ['CONFIRMED', 'FALSE_POSITIVE', 'RISK_ACCEPTED'],
  CONFIRMED: ['REMEDIATING', 'FIXED', 'FALSE_POSITIVE'],
  RISK_ACCEPTED: ['REOPENED', 'REMEDIATING'],
  REMEDIATING: ['FIXED', 'REOPENED'],
  FIXED: ['REOPENED'],
  REOPENED: ['REMEDIATING', 'FIXED'],
  FALSE_POSITIVE: ['REOPENED'],
}

export function allowedTransitions(status: string): FindingStatus[] {
  const transitions = FINDING_TRANSITIONS[status as FindingStatus]
  return transitions ? [...transitions] : []
}

export function findingStatusLabel(status: string): string {
  return FINDING_STATUS_LABEL[status as FindingStatus] ?? status
}

export function findingStatusTone(status: string): Tone {
  return FINDING_STATUS_TONE[status as FindingStatus] ?? 'neutral'
}

export const SEVERITY_LABEL: Record<Severity, string> = {
  CRITICAL: '严重',
  HIGH: '高危',
  MEDIUM: '中危',
  LOW: '低危',
  INFO: '信息',
}

export const SEVERITY_TONE: Record<Severity, Tone> = {
  CRITICAL: 'danger',
  HIGH: 'danger',
  MEDIUM: 'warn',
  LOW: 'info',
  INFO: 'neutral',
}

export function severityLabel(severity: string): string {
  return SEVERITY_LABEL[severity as Severity] ?? severity
}

export function severityTone(severity: string): Tone {
  return SEVERITY_TONE[severity as Severity] ?? 'neutral'
}


export const RETEST_RESULT_LABEL: Record<RetestResult, string> = {
  STILL_VULNERABLE: '漏洞仍存在',
  FIXED: '已修复',
  INCONCLUSIVE: '需人工复核',
  ERROR: '执行异常',
}

export const RETEST_RESULT_TONE: Record<RetestResult, Tone> = {
  STILL_VULNERABLE: 'danger',
  FIXED: 'ok',
  INCONCLUSIVE: 'warn',
  ERROR: 'danger',
}

export function retestResultLabel(result: string): string {
  return RETEST_RESULT_LABEL[result as RetestResult] ?? result
}

export function retestResultTone(result: string): Tone {
  return RETEST_RESULT_TONE[result as RetestResult] ?? 'neutral'
}

export const RETEST_EXECUTION_LABEL: Record<RetestExecutionMode, string> = {
  DETERMINISTIC_PLAYBOOK: 'PoC 验证脚本',
  AI_ADAPTIVE_FALLBACK: 'AI 自适应复测',
}

export function retestExecutionLabel(mode: string): string {
  return RETEST_EXECUTION_LABEL[mode as RetestExecutionMode] ?? mode
}

export function retestExecutionTone(mode: string): Tone {
  return mode === 'DETERMINISTIC_PLAYBOOK' ? 'ok' : 'warn'
}
