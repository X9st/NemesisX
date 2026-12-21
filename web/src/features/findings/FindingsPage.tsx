import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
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
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canTriage = can('finding:triage_status')
  const [statusFilter, setStatusFilter] = useState('')
  const [severityFilter, setSeverityFilter] = useState('')
  const [engagementFilter, setEngagementFilter] = useState('')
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
  const total = findings.length
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages)
    }
  }, [page, totalPages])
  const safePage = Math.min(page, totalPages)
  const pageItems = findings.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE)

  const openFinding = (findingId: string): void => {
    void navigate({ to: '/findings/$findingId', params: { findingId } })
  }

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
      <div className="flex w-full flex-col gap-4 p-6">
        {!workspaceId ? (
          <Notice tone="warn">
            尚未选择工作空间，请先前往{' '}
            <Link to="/settings" className="underline">
              设置 → 工作区
            </Link>{' '}
            创建工作空间。
          </Notice>
        ) : null}

        {workspaceId ? (
        <div className="overflow-hidden rounded-xl border border-slate-200/80 bg-white">
          <div className="flex flex-wrap items-center gap-2 border-b border-slate-200/70 px-4 py-3">
            <h1 className="mr-1 text-[15px] font-semibold text-slate-900">漏洞中心</h1>
          <Select
            aria-label="按状态过滤"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
            className="w-40!"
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
            className="w-40!"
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
            className="w-40!"
          >
            <option value="">全部任务</option>
            {(engagementsQuery.data ?? []).map((engagement) => (
              <option key={engagement.id} value={engagement.id}>
                {engagement.name}
              </option>
            ))}
          </Select>
          <span className="ml-auto text-[13px] text-slate-600 tabular-nums">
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
          <div className="overflow-hidden">
            <div className="overflow-x-auto">
              <table className={cn(tableClass, 'min-w-[880px] table-fixed')}>
                <thead>
                  <tr className={tableHeadRowClass}>
                    <th className={cn(tableHeadCellClass, 'px-4')}>漏洞</th>
                    <th className={cn(tableHeadCellClass, 'w-[88px] whitespace-nowrap')}>级别</th>
                    <th className={cn(tableHeadCellClass, 'w-[112px] whitespace-nowrap')}>状态</th>
                    <th className={cn(tableHeadCellClass, 'w-[144px] whitespace-nowrap')}>更新时间</th>
                    <th className={cn(tableHeadCellClass, 'w-[152px] whitespace-nowrap px-4 text-right')}>
                      操作
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {pageItems.map((finding) => (
                    <tr
                      key={finding.id}
                      onClick={() => openFinding(finding.id)}
                      className={cn(tableBodyRowClass, 'cursor-pointer')}
                    >
                      <td className={cn(tableCellClass, 'min-w-0 px-4')}>
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation()
                            openFinding(finding.id)
                          }}
                          className="block w-full min-w-0 text-left"
                        >
                          <span className="block truncate text-[14px] font-medium text-slate-900">
                            {finding.title}
                          </span>
                          <span className="mt-0.5 block truncate text-[12px] text-ink-subtle">
                            {vulnClassLabel(finding.vuln_class)} · 资产{' '}
                            <span className="font-mono">{shortId(finding.asset_id, 8)}</span>
                          </span>
                        </button>
                      </td>
                      <td className={cn(tableCellClass, 'w-[88px] whitespace-nowrap')}>
                        <Badge tone={severityTone(finding.severity)}>
                          {SEVERITY_LABEL[finding.severity]}
                        </Badge>
                      </td>
                      <td className={cn(tableCellClass, 'w-[112px] whitespace-nowrap')}>
                        <Badge tone={FINDING_STATUS_TONE[finding.status]}>
                          {FINDING_STATUS_LABEL[finding.status]}
                        </Badge>
                      </td>
                      <td
                        className={cn(
                          tableCellClass,
                          'w-[144px] whitespace-nowrap text-[13px] text-ink-subtle tabular-nums',
                        )}
                      >
                        {formatRelativeTime(finding.updated_at)}
                      </td>
                      <td
                        className={cn(tableCellClass, 'w-[152px] whitespace-nowrap px-4')}
                        onClick={(event) => event.stopPropagation()}
                      >
                        <div className="flex items-center justify-end gap-1.5">
                          <IconButton
                            icon={Eye}
                            label={`查看漏洞 ${finding.title}`}
                            title="查看详情"
                            onClick={() => openFinding(finding.id)}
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
                  ))}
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
        ) : null}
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
