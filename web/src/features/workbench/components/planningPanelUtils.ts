import type {
  EngagementConstraintOut,
  EngagementGoalOut,
  EngagementScopeRuleOut,
} from '@/api/types'

export const GOAL_STATUS_LABEL: Record<EngagementGoalOut['status'], string> = {
  PENDING: '待开始',
  IN_PROGRESS: '进行中',
  ACHIEVED: '已达成',
  BLOCKED: '已阻塞',
}

export const GOAL_STATUS_CLASS: Record<EngagementGoalOut['status'], string> = {
  PENDING: 'bg-slate-100 text-slate-600',
  IN_PROGRESS: 'bg-amber-50 text-amber-700',
  ACHIEVED: 'bg-emerald-50 text-emerald-700',
  BLOCKED: 'bg-red-50 text-red-600',
}

export const CONSTRAINT_EFFECT_LABEL: Record<EngagementConstraintOut['effect'], string> = {
  ALLOW: '允许',
  DENY: '禁止',
}

export const CONSTRAINT_CATEGORY_LABEL: Record<
  EngagementConstraintOut['category'],
  string
> = {
  scope: '范围',
  vuln_rule: '漏洞规则',
  quota: '配额',
  auth: '认证',
  general: '通用',
}

export const MATCH_TYPE_LABEL: Record<EngagementScopeRuleOut['match_type'], string> = {
  DOMAIN_WILDCARD: '域名通配',
  CIDR: 'CIDR',
  URL_REGEX: 'URL 正则',
  PORT_RANGE: '端口范围',
}

export function scopeEffectLabel(effect: EngagementScopeRuleOut['effect']): string {
  return effect === 'DENY' ? '拦截' : '允许'
}
