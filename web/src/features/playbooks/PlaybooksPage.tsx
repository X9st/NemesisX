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
import { PageHeader } from '@/components/ui/SectionHeader'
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
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-full min-h-0 w-full flex-col gap-4 px-6 py-8 lg:px-10">
        <PageHeader
          title="复测脚本库"
          description="将已确认漏洞沉淀为自动化验证脚本，支持一键 0 消耗复测与 CI/CD 集成。"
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

        {playbooksQuery.isError ? (
          <Notice tone="danger">复测脚本加载失败：{errorMessage(playbooksQuery.error)}</Notice>
        ) : null}

        {workspaceId && playbooksQuery.isPending ? (
          <CenteredSpinner label="正在加载复测脚本…" />
        ) : null}

        {playbooksQuery.isSuccess && playbooks.length === 0 ? (
          <EmptyState
            icon={<BookOpen className="size-4" aria-hidden="true" />}
            title="还没有复测脚本"
            description="当漏洞被确认后，系统会自动生成 PoC 验证脚本；也可以在漏洞详情中手动触发复测来生成。"
          />
        ) : null}

        {playbooks.length > 0 ? (
          <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
            <div className="flex min-h-0 flex-col overflow-hidden rounded-lg border border-line bg-panel">
              <div className="flex shrink-0 items-center justify-between border-b border-line bg-panel-raised/70 px-3 py-2.5 text-[13px] tracking-wide text-ink-muted">
                <span className="font-medium">复测脚本列表</span>
                <span className="font-mono">{total}</span>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto">
                <ul className="divide-y divide-line">
                  {pageItems.map((playbook) => {
                    const active = playbook.id === selectedId
                    const findingLabel = shortId(playbook.finding_id, 8)
                    return (
                      <li
                        key={playbook.id}
                        className={cn(
                          'flex items-center gap-2 px-3 py-2.5 transition-colors duration-150',
                          active ? 'bg-accent-soft' : 'hover:bg-panel-raised',
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => setSelectedId(playbook.id)}
                          aria-pressed={active}
                          className="flex min-w-0 flex-1 flex-col gap-1 text-left"
                        >
                          <span className="flex items-center gap-1.5">
                            <span className="min-w-0 flex-1 truncate font-mono text-[13px] text-ink">
                              漏洞 {findingLabel}
                            </span>
                            <Badge tone="neutral" mono>
                              v{playbook.version}
                            </Badge>
                            <Badge tone={playbook.is_verified ? 'ok' : 'warn'}>
                              {playbook.is_verified ? '已验证' : '未验证'}
                            </Badge>
                          </span>
                          <span className="flex items-center gap-1.5 font-mono text-[12px] text-ink-subtle">
                            <span>{playbookFormatLabel(playbook.format)}</span>
                            <span>·</span>
                            <span>
                              {playbook.last_run_status
                                ? retestResultLabel(playbook.last_run_status)
                                : '尚未复测'}
                            </span>
                            <span className="ml-auto">
                              {formatRelativeTime(playbook.updated_at)}
                            </span>
                          </span>
                        </button>
                        <div className="flex shrink-0 items-center gap-1.5">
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
              </div>
              <TablePagination
                page={safePage}
                pageSize={PAGE_SIZE}
                total={total}
                onPageChange={setPage}
                className="shrink-0 px-3"
              />
            </div>

            <div className="min-h-[480px] overflow-hidden rounded-lg border border-line bg-panel">
              {selected ? (
                detailQuery.isPending && selectedId ? (
                  <CenteredSpinner label="正在加载脚本内容…" />
                ) : (
                  <PlaybookEditor
                    playbook={selected}
                    canEdit={canEdit}
                    onSaved={onSaved}
                    onDeleted={onDeleted}
                  />
                )
              ) : (
                <div className="flex h-full items-center justify-center p-6">
                  <EmptyState
                    title="从左侧选择一个复测脚本"
                    description="选中后即可在右侧查看与编辑 YAML 验证步骤；保存时版本号递增，验证状态会重置。"
                  />
                </div>
              )}
            </div>
          </div>
        ) : null}
      </div>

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
