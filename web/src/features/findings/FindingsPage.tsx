import { useMemo, useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Bug, Funnel } from 'lucide-react'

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
import { FINDING_STATUS_LABEL, SEVERITY_LABEL } from '@/lib/findingStatus'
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
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-6 py-6">
        <PageHeader
          eyebrow="Findings"
          title="漏洞中心"
          description="跨战役聚合漏洞，流转状态并触发 0-Token 剧本复测。"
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

        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-panel px-3 py-2">
          <span className="inline-flex items-center gap-1.5 text-[11px] text-ink-subtle">
            <Funnel className="size-3" aria-hidden="true" />
            过滤
          </span>
          <Select
            aria-label="按状态过滤"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
            className="h-7 w-32 text-[11px]"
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
            className="h-7 w-32 text-[11px]"
          >
            <option value="">全部级别</option>
            {SEVERITIES.map((severity) => (
              <option key={severity} value={severity}>
                {SEVERITY_LABEL[severity]}
              </option>
            ))}
          </Select>
          <Select
            aria-label="按战役过滤"
            value={engagementFilter}
            onChange={(event) => setEngagementFilter(event.target.value)}
            className="h-7 w-48 text-[11px]"
          >
            <option value="">全部战役</option>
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
            description="调整筛选条件，或进入战役工作台继续探索。"
          />
        ) : null}

        {findings.length > 0 ? (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_420px]">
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
                                {finding.vuln_class} · 资产 {shortId(finding.asset_id)}
                              </span>
                            </button>
                          </td>
                          <td className="px-3 py-2.5">
                            <Badge tone={finding.severity === 'INFO' ? 'neutral' : 'danger'} mono>
                              {finding.severity}
                            </Badge>
                          </td>
                          <td className="px-3 py-2.5">
                            <Badge tone="neutral" mono>
                              {finding.status}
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
                    description="右侧将展示漏洞描述、修复建议、状态流转与 0-Token 复测结果。"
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
