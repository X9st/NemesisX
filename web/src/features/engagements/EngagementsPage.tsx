import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Archive, Download, FolderOpen, Plus, Swords } from 'lucide-react'

import { downloadEngagementArchive, listEngagements } from '@/api/engagements'
import type { EngagementOut } from '@/api/types'
import { RequirePermission } from '@/components/RequirePermission'
import { Badge } from '@/components/ui/Badge'
import { Button, buttonClass } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { StatusPill } from '@/components/ui/StatusPill'
import { CreateEngagementDialog } from '@/features/engagements/CreateEngagementDialog'
import { RestoreArchiveDialog } from '@/features/engagements/RestoreArchiveDialog'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatRelativeTime, shortId, summarizeTokens } from '@/lib/format'
import { toast } from '@/stores/toastStore'

function readSearchFlag(value: unknown): boolean {
  return value === '1' || value === 'true'
}

export function EngagementsPage() {
  const workspaceId = useWorkspaceId()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const rawSearch = useSearch({ strict: false }) as unknown as Record<string, unknown>
  const [createOpen, setCreateOpen] = useState(false)
  const [restoreOpen, setRestoreOpen] = useState(false)
  const [exportingId, setExportingId] = useState<string | null>(null)

  useEffect(() => {
    if (readSearchFlag(rawSearch.new)) {
      setCreateOpen(true)
    }
    if (readSearchFlag(rawSearch.restore)) {
      setRestoreOpen(true)
    }
  }, [rawSearch.new, rawSearch.restore])

  const clearSearch = (): void => {
    void navigate({ to: '/engagements', search: {}, replace: true })
  }

  const engagementsQuery = useQuery({
    queryKey: ['engagements', workspaceId],
    queryFn: () => listEngagements(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const onExport = async (engagement: EngagementOut): Promise<void> => {
    setExportingId(engagement.id)
    try {
      await downloadEngagementArchive(engagement.id, `${engagement.name || engagement.id}.nmx`)
      toast.success('归档导出已开始下载')
    } catch (err) {
      toast.error(errorMessage(err, '导出归档失败'))
    } finally {
      setExportingId(null)
    }
  }

  const engagements = engagementsQuery.data ?? []

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-6 py-6">
        <PageHeader
          eyebrow="Engagements"
          title="评估战役"
          description="每个战役对应一次可回溯、可分叉的授权评估工程，进入工作台查看实时攻击路径。"
          actions={
            <>
              <RequirePermission permission="engagement:create_and_run" fallback={null}>
                <Button
                  icon={<FolderOpen className="size-3.5" aria-hidden="true" />}
                  onClick={() => setRestoreOpen(true)}
                >
                  恢复归档
                </Button>
                <Button
                  variant="primary"
                  icon={<Plus className="size-3.5" aria-hidden="true" />}
                  onClick={() => setCreateOpen(true)}
                >
                  新建战役
                </Button>
              </RequirePermission>
            </>
          }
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

        {engagementsQuery.isError ? (
          <Notice tone="danger">
            战役列表加载失败：{errorMessage(engagementsQuery.error)}
          </Notice>
        ) : null}

        {workspaceId && engagementsQuery.isPending ? (
          <CenteredSpinner label="正在加载战役…" />
        ) : null}

        {engagementsQuery.isSuccess && engagements.length === 0 ? (
          <EmptyState
            icon={<Swords className="size-4" aria-hidden="true" />}
            title="还没有评估战役"
            description="新建战役并选择只读或主动验证模式，随后进入安全 IDE 工作台观察 AI 的每一步推理与工具调用。"
            action={
              <RequirePermission permission="engagement:create_and_run" fallback={null}>
                <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
                  新建战役
                </Button>
              </RequirePermission>
            }
          />
        ) : null}

        {engagements.length > 0 ? (
          <div className="overflow-hidden rounded-lg border border-line bg-panel">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-line text-[11px] tracking-wide text-ink-subtle">
                    <th className="px-4 py-2.5 font-medium">战役</th>
                    <th className="px-3 py-2.5 font-medium">状态</th>
                    <th className="px-3 py-2.5 font-medium">模式</th>
                    <th className="px-3 py-2.5 text-right font-medium">Token 用量</th>
                    <th className="px-3 py-2.5 font-medium">更新时间</th>
                    <th className="px-4 py-2.5 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {engagements.map((engagement) => (
                    <tr key={engagement.id} className="transition-colors duration-150 hover:bg-panel-raised">
                      <td className="px-4 py-3">
                        <Link
                          to="/engagements/$eid"
                          params={{ eid: engagement.id }}
                          className="block min-w-0"
                        >
                          <span className="block truncate font-medium text-ink hover:text-accent">
                            {engagement.name}
                          </span>
                          <span className="mt-0.5 block font-mono text-[11px] text-ink-subtle">
                            {shortId(engagement.id, 12)}
                          </span>
                        </Link>
                      </td>
                      <td className="px-3 py-3">
                        <StatusPill status={engagement.status} />
                      </td>
                      <td className="px-3 py-3">
                        <Badge tone={engagement.operation_mode === 'ACTIVE_VERIFY' ? 'warn' : 'neutral'}>
                          {engagement.operation_mode}
                        </Badge>
                      </td>
                      <td className="px-3 py-3 text-right font-mono text-[11px] text-ink-muted tabular-nums">
                        {summarizeTokens(engagement.token_usage)}
                      </td>
                      <td className="px-3 py-3 text-[11px] text-ink-subtle">
                        {formatRelativeTime(engagement.updated_at)}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          {can('evidence:export_raw') ? (
                            <Button
                              size="sm"
                              variant="ghost"
                              loading={exportingId === engagement.id}
                              icon={<Download className="size-3" aria-hidden="true" />}
                              onClick={() => void onExport(engagement)}
                              title="导出 .nmx 归档"
                              aria-label={`导出 ${engagement.name} 归档`}
                            >
                              归档
                            </Button>
                          ) : null}
                          <Link
                            to="/engagements/$eid"
                            params={{ eid: engagement.id }}
                            className={buttonClass('secondary', 'sm')}
                          >
                            进入工作台
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex items-center gap-2 border-t border-line px-4 py-2 text-[11px] text-ink-subtle">
              <Archive className="size-3" aria-hidden="true" />
              共 {engagements.length} 个战役 · 支持 .nmx 归档导出与恢复
            </div>
          </div>
        ) : null}
      </div>

      {workspaceId ? (
        <>
          <CreateEngagementDialog
            open={createOpen}
            workspaceId={workspaceId}
            onClose={() => {
              setCreateOpen(false)
              clearSearch()
            }}
            onCreated={() => {
              void queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
            }}
          />
          <RestoreArchiveDialog
            open={restoreOpen}
            workspaceId={workspaceId}
            onClose={() => {
              setRestoreOpen(false)
              clearSearch()
            }}
          />
        </>
      ) : null}
    </div>
  )
}
