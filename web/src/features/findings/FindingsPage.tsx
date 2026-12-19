import { useEffect, useMemo, useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bug, Eye, Pencil, Trash2 } from 'lucide-react'

import { listEngagements } from '@/api/engagements'
import { deleteFinding, listFindings } from '@/api/findings'
import type { FindingOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Select } from '@/components/ui/Field'
import { IconButton } from '@/components/ui/IconButton'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { TablePagination } from '@/components/ui/TablePagination'
import { cn } from '@/components/ui/cn'
import {
  tableBodyRowClass,
  tableCellClass,
  tableClass,
  tableHeadCellClass,
  tableHeadRowClass,
} from '@/components/ui/tableStyles'
import { FindingDetail } from '@/features/findings/FindingDetail'
import { FindingEditDrawer } from '@/features/findings/FindingEditDrawer'
import { usePermissions } from '@/hooks/usePermissions'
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
import { toast } from '@/stores/toastStore'

const PAGE_SIZE = 20

export function FindingsPage() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canTriage = can('finding:triage_status')
  const [statusFilter, setStatusFilter] = useState('')
  const [severityFilter, setSeverityFilter] = useState('')
  const [engagementFilter, setEngagementFilter] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [editTarget, setEditTarget] = useState<FindingOut | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<FindingOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  useEffect(() => {
    setPage(1)
  }, [statusFilter, severityFilter, engagementFilter])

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
  const total = findings.length
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages)
    }
  }, [page, totalPages])
  const safePage = Math.min(page, totalPages)
  const pageItems = findings.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE)

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['findings'] })
    await queryClient.invalidateQueries({ queryKey: ['playbooks'] })
    await queryClient.invalidateQueries({ queryKey: ['overview'] })
  }

  const onConfirmDelete = async (): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteFinding(deleteTarget.id)
      await refresh()
      if (selectedId === deleteTarget.id) {
        setSelectedId(null)
      }
      toast.success(`已删除漏洞「${deleteTarget.title}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除漏洞失败'))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-6 px-6 py-8 lg:px-10">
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
            className="w-44!"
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
            className="w-44!"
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
            className="w-44!"
          >
            <option value="">全部任务</option>
            {(engagementsQuery.data ?? []).map((engagement) => (
              <option key={engagement.id} value={engagement.id}>
                {engagement.name}
              </option>
            ))}
          </Select>
          <span className="ml-auto font-mono text-[13px] text-ink-subtle">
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
                <table className={cn(tableClass, 'min-w-[760px]')}>
                  <thead>
                    <tr className={tableHeadRowClass}>
                      <th className={cn(tableHeadCellClass, 'px-4')}>漏洞</th>
                      <th className={tableHeadCellClass}>级别</th>
                      <th className={tableHeadCellClass}>状态</th>
                      <th className={tableHeadCellClass}>更新时间</th>
                      <th className={cn(tableHeadCellClass, 'px-4 text-right')}>操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {pageItems.map((finding) => {
                      const active = finding.id === selectedId
                      return (
                        <tr
                          key={finding.id}
                          className={cn(tableBodyRowClass, active ? 'bg-accent-soft' : '')}
                        >
                          <td className={cn(tableCellClass, 'px-4')}>
                            <button
                              type="button"
                              onClick={() => setSelectedId(finding.id)}
                              className="block w-full min-w-0 text-left"
                              aria-pressed={active}
                            >
                              <span className="block truncate font-medium text-ink">
                                {finding.title}
                              </span>
                              <span className="mt-0.5 block font-mono text-[13px] text-ink-subtle">
                                {vulnClassLabel(finding.vuln_class)} · 资产{' '}
                                {shortId(finding.asset_id, 8)}
                              </span>
                            </button>
                          </td>
                          <td className={tableCellClass}>
                            <Badge tone={severityTone(finding.severity)}>
                              {SEVERITY_LABEL[finding.severity]}
                            </Badge>
                          </td>
                          <td className={tableCellClass}>
                            <Badge tone={FINDING_STATUS_TONE[finding.status]}>
                              {FINDING_STATUS_LABEL[finding.status]}
                            </Badge>
                          </td>
                          <td className={cn(tableCellClass, 'text-[13px] text-ink-subtle')}>
                            {formatRelativeTime(finding.updated_at)}
                          </td>
                          <td className={cn(tableCellClass, 'px-4')}>
                            <div className="flex items-center justify-end gap-1.5">
                              <IconButton
                                icon={Eye}
                                label={`查看漏洞 ${finding.title}`}
                                title="查看详情"
                                onClick={() => setSelectedId(finding.id)}
                              />
                              {canTriage ? (
                                <>
                                  <IconButton
                                    icon={Pencil}
                                    label={`编辑 ${finding.title}`}
                                    title="编辑漏洞"
                                    onClick={() => setEditTarget(finding)}
                                  />
                                  <IconButton
                                    icon={Trash2}
                                    tone="danger"
                                    label={`删除 ${finding.title}`}
                                    title="删除漏洞"
                                    onClick={() => {
                                      setDeleteError(null)
                                      setDeleteTarget(finding)
                                    }}
                                  />
                                </>
                              ) : null}
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              <TablePagination
                page={safePage}
                pageSize={PAGE_SIZE}
                total={total}
                onPageChange={setPage}
              />
            </div>

            <div className="min-h-96 overflow-hidden rounded-lg border border-line bg-panel">
              {selected ? (
                <FindingDetail
                  finding={selected}
                  onUpdated={() => {
                    void findingsQuery.refetch()
                  }}
                  onDeleted={() => {
                    setSelectedId(null)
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

      {editTarget ? (
        <FindingEditDrawer
          open={Boolean(editTarget)}
          finding={editTarget}
          onClose={() => setEditTarget(null)}
          onSaved={() => {
            void refresh()
          }}
        />
      ) : null}
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="删除漏洞"
        description={
          <>
            确定删除漏洞「
            <span className="font-medium text-ink">{deleteTarget?.title}</span>
            」吗？删除后该漏洞及其关联的复测脚本将从列表隐藏，历史复测记录保留在数据库中。
          </>
        }
        confirmLabel="确认删除"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void onConfirmDelete()}
        onClose={() => {
          if (!deleting) {
            setDeleteTarget(null)
            setDeleteError(null)
          }
        }}
      />
    </div>
  )
}
