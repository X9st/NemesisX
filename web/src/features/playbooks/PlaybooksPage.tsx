import { useEffect, useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BookOpen, Pencil, Trash2 } from 'lucide-react'

import { deletePlaybook, getPlaybook, listPlaybooks } from '@/api/playbooks'
import type { PlaybookOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { IconButton } from '@/components/ui/IconButton'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { TablePagination } from '@/components/ui/TablePagination'
import { cn } from '@/components/ui/cn'
import { PlaybookEditor } from '@/features/playbooks/PlaybookEditor'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { retestResultLabel } from '@/lib/findingStatus'
import { playbookFormatLabel } from '@/lib/labels'
import { formatRelativeTime, shortId } from '@/lib/format'
import { toast } from '@/stores/toastStore'

const PAGE_SIZE = 20

export function PlaybooksPage() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canEdit = can('playbook:execute_retest')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [deleteTarget, setDeleteTarget] = useState<PlaybookOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const playbooksQuery = useQuery({
    queryKey: ['playbooks', workspaceId],
    queryFn: () => listPlaybooks(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const detailQuery = useQuery({
    queryKey: ['playbook', selectedId],
    queryFn: () => getPlaybook(selectedId ?? ''),
    enabled: Boolean(selectedId),
  })

  const playbooks = playbooksQuery.data ?? []
  const selected = detailQuery.data ?? playbooks.find((item) => item.id === selectedId) ?? null

  const total = playbooks.length
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  useEffect(() => {
    if (page > totalPages) {
      setPage(totalPages)
    }
  }, [page, totalPages])
  const safePage = Math.min(page, totalPages)
  const pageItems = playbooks.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE)

  const onSaved = (updated: PlaybookOut): void => {
    queryClient.setQueryData(['playbook', updated.id], updated)
    void queryClient.invalidateQueries({ queryKey: ['playbooks', workspaceId] })
  }

  const onDeleted = (): void => {
    setSelectedId(null)
    void queryClient.invalidateQueries({ queryKey: ['playbooks', workspaceId] })
    void queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
  }

  const onConfirmDelete = async (): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deletePlaybook(deleteTarget.id)
      await queryClient.invalidateQueries({ queryKey: ['playbooks', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      if (selectedId === deleteTarget.id) {
        setSelectedId(null)
      }
      toast.success('复测脚本已删除')
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除复测脚本失败'))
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

        {playbooksQuery.isError ? (
          <Notice tone="danger">复测脚本加载失败：{errorMessage(playbooksQuery.error)}</Notice>
        ) : null}

        {workspaceId ? (
          <div className="overflow-hidden rounded-xl border border-slate-200/80 bg-white">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 px-4 py-3">
              <div className="flex items-baseline gap-2">
                <h1 className="text-[18px] leading-tight font-semibold tracking-tight text-slate-900">复测脚本库</h1>
                <span className="text-[12px] text-slate-600 tabular-nums">共 {total} 条</span>
              </div>
            </div>

            {playbooksQuery.isPending ? (
              <div className="flex min-h-56 items-center justify-center p-6">
                <CenteredSpinner label="正在加载复测脚本…" />
              </div>
            ) : playbooksQuery.isSuccess && playbooks.length === 0 ? (
              <div className="p-6">
                <EmptyState
                  icon={<BookOpen className="size-4" aria-hidden="true" />}
                  title="还没有复测脚本"
                  description="当漏洞被确认后，系统会自动生成 PoC 验证脚本；也可以在漏洞详情中手动触发复测来生成。"
                />
              </div>
            ) : (
              <>
                <ul className="divide-y divide-slate-200/70">
                  {pageItems.map((playbook) => {
                    const findingLabel = shortId(playbook.finding_id, 8)
                    return (
                      <li
                        key={playbook.id}
                        onClick={() => setSelectedId(playbook.id)}
                        className="flex cursor-pointer flex-wrap items-center gap-3 px-4 py-3 transition-colors duration-150 hover:bg-slate-50"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="min-w-0 truncate text-[13px] font-medium text-slate-900">
                              漏洞 {findingLabel}
                            </span>
                            <Badge tone="neutral" mono>
                              v{playbook.version}
                            </Badge>
                            <Badge tone={playbook.is_verified ? 'ok' : 'warn'}>
                              {playbook.is_verified ? '已验证' : '未验证'}
                            </Badge>
                            <span className="text-[12px] text-slate-600">
                              {playbookFormatLabel(playbook.format)}
                            </span>
                            <span className="text-[12px] text-slate-600">·</span>
                            <span className="text-[12px] text-slate-600">
                              {playbook.last_run_status
                                ? retestResultLabel(playbook.last_run_status)
                                : '尚未复测'}
                            </span>
                          </div>
                          <p className="mt-1 text-[12px] text-slate-600">
                            更新于 {formatRelativeTime(playbook.updated_at)} · 点开可查看或编辑 YAML 验证脚本
                          </p>
                        </div>
                        <div
                          className="flex shrink-0 items-center gap-0.5"
                          onClick={(event) => event.stopPropagation()}
                        >
                          <IconButton
                            icon={Pencil}
                            label={`编辑脚本 ${findingLabel}`}
                            title="打开脚本编辑"
                            onClick={() => setSelectedId(playbook.id)}
                          />
                          {canEdit ? (
                            <IconButton
                              icon={Trash2}
                              tone="danger"
                              label={`删除脚本 ${findingLabel}`}
                              title="删除复测脚本"
                              onClick={() => {
                                setDeleteError(null)
                                setDeleteTarget(playbook)
                              }}
                            />
                          ) : null}
                        </div>
                      </li>
                    )
                  })}
                </ul>
                <TablePagination
                  page={safePage}
                  pageSize={PAGE_SIZE}
                  total={total}
                  onPageChange={setPage}
                  className="shrink-0 px-3"
                />
              </>
            )}
          </div>
        ) : null}
      </div>

      <SlideDrawer
        open={Boolean(selectedId)}
        title="复测脚本"
        description={
          selected
            ? `漏洞 ${shortId(selected.finding_id, 8)} · ${playbookFormatLabel(selected.format)} · v${selected.version}`
            : '查看与编辑 YAML 验证脚本'
        }
        onClose={() => setSelectedId(null)}
      >
        {selected ? (
          <div className={cn('flex min-h-[65vh] flex-col')}>
            {detailQuery.isPending && selectedId ? (
              <CenteredSpinner label="正在加载脚本内容…" />
            ) : (
              <PlaybookEditor
                playbook={selected}
                canEdit={canEdit}
                onSaved={onSaved}
                onDeleted={onDeleted}
              />
            )}
          </div>
        ) : null}
      </SlideDrawer>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="删除复测脚本"
        description={
          <>
            确定删除复测脚本「v{deleteTarget?.version}（关联漏洞{' '}
            <span className="font-mono">{shortId(deleteTarget?.finding_id, 8)}</span>）」吗？删除
            后脚本将不再出现在复测脚本库中，历史复测记录保留。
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
