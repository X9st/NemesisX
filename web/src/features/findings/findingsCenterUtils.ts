import type { AssetOut, EngagementOut, FindingOut } from '@/api/types'
import { FINDING_STATUSES, type FindingStatus, type Severity } from '@/lib/enums'
import { FINDING_STATUS_LABEL, SEVERITY_LABEL } from '@/lib/findingStatus'
import { shortId } from '@/lib/format'
import { vulnClassLabel } from '@/lib/labels'

export const FINDINGS_PAGE_SIZE = 20

export type FindingsViewMode = 'all' | 'engagement' | 'asset'
export type FindingsSort = 'severity' | 'updated' | 'created' | 'status'

export interface FindingStats {
  total: number
  pending: number
  critical: number
  high: number
  medium: number
  low: number
}

export type FindingStatKind = keyof FindingStats

export interface FindingFilterState {
  search: string
  severity: string
  status: string
  vulnClass: string
  engagementId: string
}

export const DEFAULT_FINDING_FILTERS: FindingFilterState = {
  search: '',
  severity: '',
  status: '',
  vulnClass: '',
  engagementId: '',
}

export const SEVERITY_QUICK_FILTERS: readonly { value: string; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'CRITICAL', label: '严重' },
  { value: 'HIGH', label: '高危' },
  { value: 'MEDIUM', label: '中危' },
  { value: 'LOW', label: '低危' },
]

export const SORT_OPTIONS: readonly { value: FindingsSort; label: string }[] = [
  { value: 'severity', label: '按严重度' },
  { value: 'updated', label: '按更新时间' },
  { value: 'created', label: '按发现时间' },
  { value: 'status', label: '按状态' },
]

const SEVERITY_RANK: Record<string, number> = {
  CRITICAL: 4,
  HIGH: 3,
  MEDIUM: 2,
  LOW: 1,
  INFO: 0,
}

const STATUS_RANK: Record<string, number> = {
  TRIAGING: 0,
  REOPENED: 1,
  CONFIRMED: 2,
  REMEDIATING: 3,
  FIXED: 4,
  RISK_ACCEPTED: 5,
  FALSE_POSITIVE: 6,
}

export function computeFindingStats(items: readonly FindingOut[]): FindingStats {
  const stats: FindingStats = {
    total: items.length,
    pending: 0,
    critical: 0,
    high: 0,
    medium: 0,
    low: 0,
  }
  for (const item of items) {
    if (item.status === 'TRIAGING') {
      stats.pending += 1
    }
    switch (item.severity) {
      case 'CRITICAL':
        stats.critical += 1
        break
      case 'HIGH':
        stats.high += 1
        break
      case 'MEDIUM':
        stats.medium += 1
        break
      case 'LOW':
        stats.low += 1
        break
      default:
        break
    }
  }
  return stats
}

function stripMarkdown(markdown: string | null | undefined): string {
  if (!markdown) {
    return ''
  }
  return markdown
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/[#>*`~_[\]()!-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

export function findingSummaryText(finding: FindingOut): string {
  const summary =
    stripMarkdown(finding.description_md) ||
    stripMarkdown(finding.remediation_md) ||
    stripMarkdown(finding.report_md)
  if (summary) {
    return summary.length > 120 ? `${summary.slice(0, 120)}…` : summary
  }
  return `${vulnClassLabel(finding.vuln_class)} · 暂无摘要`
}

export function filterFindings(
  items: readonly FindingOut[],
  filters: FindingFilterState,
  lookups?: {
    assetLabel?: (assetId: string) => string
    engagementName?: (engagementId: string) => string
  },
): FindingOut[] {
  const keyword = filters.search.trim().toLowerCase()
  return items.filter((item) => {
    if (filters.severity && item.severity !== filters.severity) {
      return false
    }
    if (filters.status && item.status !== filters.status) {
      return false
    }
    if (filters.vulnClass && item.vuln_class !== filters.vulnClass) {
      return false
    }
    if (filters.engagementId && item.engagement_id !== filters.engagementId) {
      return false
    }
    if (!keyword) {
      return true
    }
    const haystack = [
      item.title,
      item.vuln_class,
      vulnClassLabel(item.vuln_class),
      item.description_md ?? '',
      item.remediation_md ?? '',
      item.report_md ?? '',
      item.id,
      item.asset_id,
      lookups?.assetLabel?.(item.asset_id) ?? '',
      lookups?.engagementName?.(item.engagement_id) ?? '',
      SEVERITY_LABEL[item.severity] ?? '',
      FINDING_STATUS_LABEL[item.status] ?? '',
    ]
      .join(' ')
      .toLowerCase()
    return haystack.includes(keyword)
  })
}

export function sortFindings(
  items: readonly FindingOut[],
  sort: FindingsSort,
): FindingOut[] {
  const sorted = [...items]
  sorted.sort((a, b) => {
    if (sort === 'updated') {
      return b.updated_at.localeCompare(a.updated_at)
    }
    if (sort === 'created') {
      return b.created_at.localeCompare(a.created_at)
    }
    if (sort === 'status') {
      const diff = (STATUS_RANK[a.status] ?? 99) - (STATUS_RANK[b.status] ?? 99)
      if (diff !== 0) {
        return diff
      }
    }
    const severityDiff =
      (SEVERITY_RANK[b.severity] ?? 0) - (SEVERITY_RANK[a.severity] ?? 0)
    if (severityDiff !== 0) {
      return severityDiff
    }
    return b.updated_at.localeCompare(a.updated_at)
  })
  return sorted
}

export function vulnClassOptions(
  findings: readonly FindingOut[],
): { value: string; label: string }[] {
  const values = Array.from(new Set(findings.map((item) => item.vuln_class))).sort()
  return values.map((value) => ({ value, label: vulnClassLabel(value) }))
}

export interface FindingGroup {
  key: string
  label: string
  items: FindingOut[]
}

export function groupFindingsByEngagement(
  findings: readonly FindingOut[],
  engagements: readonly EngagementOut[],
): FindingGroup[] {
  const nameById = new Map(engagements.map((item) => [item.id, item.name]))
  const groups = new Map<string, FindingOut[]>()
  for (const finding of findings) {
    const list = groups.get(finding.engagement_id) ?? []
    list.push(finding)
    groups.set(finding.engagement_id, list)
  }
  return Array.from(groups.entries())
    .map(([key, items]) => ({
      key,
      label: nameById.get(key) ?? `任务 ${shortId(key)}`,
      items,
    }))
    .sort((a, b) => a.label.localeCompare(b.label, 'zh-CN'))
}

export function groupFindingsByAsset(
  findings: readonly FindingOut[],
  assets: readonly AssetOut[],
): FindingGroup[] {
  const assetById = new Map(assets.map((item) => [item.id, item]))
  const groups = new Map<string, FindingOut[]>()
  for (const finding of findings) {
    const list = groups.get(finding.asset_id) ?? []
    list.push(finding)
    groups.set(finding.asset_id, list)
  }
  return Array.from(groups.entries())
    .map(([key, items]) => ({
      key,
      label: assetById.get(key)?.identifier ?? `资产 ${shortId(key)}`,
      items,
    }))
    .sort((a, b) => a.label.localeCompare(b.label, 'zh-CN'))
}

function csvCell(value: string): string {
  return `"${value.replace(/"/g, '""')}"`
}

export function buildFindingsCsv(
  findings: readonly FindingOut[],
  assetLabel: (assetId: string) => string,
  engagementName: (engagementId: string) => string,
): string {
  const header = ['严重度', '漏洞名称', '类型', '资产', '状态', '所属任务', '更新时间']
  const lines = findings.map((item) =>
    [
      SEVERITY_LABEL[item.severity] ?? item.severity,
      item.title,
      vulnClassLabel(item.vuln_class),
      assetLabel(item.asset_id),
      FINDING_STATUS_LABEL[item.status] ?? item.status,
      engagementName(item.engagement_id),
      item.updated_at,
    ]
      .map((cell) => csvCell(String(cell)))
      .join(','),
  )
  return `\uFEFF${[header.join(','), ...lines].join('\n')}`
}

export function findingStatusOptions(current: string): { value: string; label: string }[] {
  const status = current as FindingStatus
  const transitions: Record<string, readonly FindingStatus[]> = {
    TRIAGING: ['CONFIRMED', 'FALSE_POSITIVE', 'RISK_ACCEPTED'],
    CONFIRMED: ['REMEDIATING', 'FIXED', 'FALSE_POSITIVE'],
    RISK_ACCEPTED: ['REOPENED', 'REMEDIATING'],
    REMEDIATING: ['FIXED', 'REOPENED'],
    FIXED: ['REOPENED'],
    REOPENED: ['REMEDIATING', 'FIXED'],
    FALSE_POSITIVE: ['REOPENED'],
  }
  const allowed = transitions[status] ?? []
  const options = [status, ...allowed]
  return options.map((value) => ({
    value,
    label: FINDING_STATUS_LABEL[value as FindingStatus] ?? value,
  }))
}

export const FINDING_SEVERITY_KEYS: readonly Severity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']

export const FINDING_STATUS_ORDER: readonly FindingStatus[] = FINDING_STATUSES
