import { useMemo, useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Bug } from 'lucide-react'

import { listEngagements } from '@/api/engagements'
import { listFindings } from '@/api/findings'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { Select } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { cn } from '@/components/ui/cn'
import { FindingDetail } from '@/features/findings/FindingDetail'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import {
  FINDING_STATUS_LABEL,
  FINDING_STATUS_TONE,
  SEVERITY_LABEL,
  severityTone,
} from '@/lib/findingStatus'
import { vulnClassLabel } from '@/lib/labels'
import { FINDING_STATUSES, SEVERITIES } from '@/lib/enums'
import { formatRelativeTime, shortId } from '@/lib/format'

export function FindingsPage() {
  const workspaceId = useWorkspaceId()
  const [statusFilter, setStatusFilter] = useState('')
  const [severityFilter, setSeverityFilter] = useState('')
  const [engagementFilter, setEngagementFilter] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const engagementsQuery = useQuery({
    queryKey: ['engagements', workspaceId],
    queryFn: () => listEngagements(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const findingsQuery = useQuery({
    queryKey: ['findings', workspaceId, engagementFilter, statusFilter, severityFilter],
    queryFn: () =>
      listFindings(workspaceId ?? '', {
        engagement_id: engagementFilter || undefined,
        status: statusFilter || undefined,
        severity: severityFilter || undefined,
      }),
    enabled: Boolean(workspaceId),
  })

  const findings = useMemo(() => findingsQuery.data ?? [], [findingsQuery.data])
  const selected = useMemo(
    () => findings.find((item) => item.id === selectedId) ?? null,
    [findings, selectedId],
  )

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-5 px-6 py-6 lg:px-8">
        <PageHeader
          title="漏洞中心"
          description="集中研判跨任务发现的漏洞，更新处理状态，并一键运行 PoC 脚本或 AI 复测验证是否已修复。"
        />

        {!workspaceId ? (
          <Notice tone="warn">
            尚未选择工作空间，请先前往{' '}
            <Link to="/settings" className="underline">
              设置 → 工作区
            </Link>{' '}
            创建工作空间。
          </Notice>
        ) : null}

        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-panel px-3 py-2">
          <Select
            aria-label="按状态过滤"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
            className="h-8 w-44 text-xs"
          >
            <option value="">全部状态</option>
            {FINDING_STATUSES.map((status) => (
              <option key={status} value={status}>
                {FINDING_STATUS_LABEL[status]}
              </option>
            ))}
          </Select>
          <Select
            aria-label="按严重级别过滤"
            value={severityFilter}
            onChange={(event) => setSeverityFilter(event.target.value)}
            className="h-8 w-44 text-xs"
          >
            <option value="">全部级别</option>
            {SEVERITIES.map((severity) => (
              <option key={severity} value={severity}>
                {SEVERITY_LABEL[severity]}
              </option>
            ))}
          </Select>
          <Select
            aria-label="按渗透任务过滤"
            value={engagementFilter}
            onChange={(event) => setEngagementFilter(event.target.value)}
            className="h-8 w-44 text-xs"
          >
            <option value="">全部任务</option>
            {(engagementsQuery.data ?? []).map((engagement) => (
              <option key={engagement.id} value={engagement.id}>
                {engagement.name}
              </option>
            ))}
          </Select>
          <span className="ml-auto font-mono text-[11px] text-ink-subtle">
            {findings.length} 条
          </span>
        </div>

        {findingsQuery.isError ? (
          <Notice tone="danger">漏洞列表加载失败：{errorMessage(findingsQuery.error)}</Notice>
        ) : null}

        {workspaceId && findingsQuery.isPending ? (
          <CenteredSpinner label="正在加载漏洞…" />
        ) : null}

        {findingsQuery.isSuccess && findings.length === 0 ? (
          <EmptyState
            icon={<Bug className="size-4" aria-hidden="true" />}
            title="没有符合条件的漏洞"
            description="调整筛选条件，或进入渗透任务工作台继续探索。"
          />
        ) : null}

        {findings.length > 0 ? (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_420px] xl:grid-cols-[minmax(0,1fr)_480px]">
            <div className="overflow-hidden rounded-lg border border-line bg-panel">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[600px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-line text-[11px] tracking-wide text-ink-subtle">
                      <th className="px-4 py-2.5 font-medium">漏洞</th>
                      <th className="px-3 py-2.5 font-medium">级别</th>
                      <th className="px-3 py-2.5 font-medium">状态</th>
                      <th className="px-3 py-2.5 font-medium">更新时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {findings.map((finding) => {
                      const active = finding.id === selectedId
                      return (
                        <tr
                          key={finding.id}
                          className={cn(
                            'transition-colors duration-150',
                            active ? 'bg-accent-soft' : 'hover:bg-panel-raised',
                          )}
                        >
                          <td className="px-4 py-2.5">
                            <button
                              type="button"
                              onClick={() => setSelectedId(finding.id)}
                              className="block w-full min-w-0 text-left"
                              aria-pressed={active}
                            >
                              <span className="block truncate font-medium text-ink">
                                {finding.title}
                              </span>
                              <span className="mt-0.5 block font-mono text-[11px] text-ink-subtle">
                                {vulnClassLabel(finding.vuln_class)} · 资产 {shortId(finding.asset_id, 8)}
                              </span>
                            </button>
                          </td>
                          <td className="px-3 py-2.5">
                            <Badge tone={severityTone(finding.severity)}>
                              {SEVERITY_LABEL[finding.severity]}
                            </Badge>
                          </td>
                          <td className="px-3 py-2.5">
                            <Badge tone={FINDING_STATUS_TONE[finding.status]}>
                              {FINDING_STATUS_LABEL[finding.status]}
                            </Badge>
                          </td>
                          <td className="px-3 py-2.5 text-[11px] text-ink-subtle">
                            {formatRelativeTime(finding.updated_at)}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="min-h-96 overflow-hidden rounded-lg border border-line bg-panel">
              {selected ? (
                <FindingDetail
                  finding={selected}
                  onUpdated={() => {
                    void findingsQuery.refetch()
                  }}
                />
              ) : (
                <div className="flex h-full min-h-64 items-center justify-center p-6">
                  <EmptyState
                    title="选择一条漏洞查看详情"
                    description="右侧将展示漏洞描述、修复建议、状态流转与复测结果。"
                  />
                </div>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}
