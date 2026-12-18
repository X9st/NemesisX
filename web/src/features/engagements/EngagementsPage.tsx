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
import { ShortId } from '@/components/ui/ShortId'
import { StatusPill } from '@/components/ui/StatusPill'
import { CreateEngagementDialog } from '@/features/engagements/CreateEngagementDialog'
import { RestoreArchiveDialog } from '@/features/engagements/RestoreArchiveDialog'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { operationModeLabel, operationModeTone } from '@/lib/labels'
import { formatRelativeTime, summarizeTokens } from '@/lib/format'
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
      toast.success('任务包导出已开始下载')
    } catch (err) {
      toast.error(errorMessage(err, '导出任务包失败'))
    } finally {
      setExportingId(null)
    }
  }

  const engagements = engagementsQuery.data ?? []

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-5 px-6 py-6 lg:px-8">
        <PageHeader
          title="渗透任务"
          description="每个渗透任务对应一次可回溯、可分叉的授权测试，进入工作台即可查看实时攻击路径与每一步推理。"
          actions={
            <>
              <RequirePermission permission="engagement:create_and_run" fallback={null}>
                <Button
                  icon={<FolderOpen className="size-3.5" aria-hidden="true" />}
                  onClick={() => setRestoreOpen(true)}
                >
                  导入任务包
                </Button>
                <Button
                  variant="primary"
                  icon={<Plus className="size-3.5" aria-hidden="true" />}
                  onClick={() => setCreateOpen(true)}
                >
                  新建渗透任务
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
            渗透任务列表加载失败：{errorMessage(engagementsQuery.error)}
          </Notice>
        ) : null}

        {workspaceId && engagementsQuery.isPending ? (
          <CenteredSpinner label="正在加载渗透任务…" />
        ) : null}

        {engagementsQuery.isSuccess && engagements.length === 0 ? (
          <EmptyState
            icon={<Swords className="size-4" aria-hidden="true" />}
            title="还没有渗透任务"
            description="新建渗透任务并选择「仅信息收集」或「允许漏洞验证」模式，随后进入安全工作台观察 AI 的每一步推理与工具调用。"
            action={
              <RequirePermission permission="engagement:create_and_run" fallback={null}>
                <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
                  新建渗透任务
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
                    <th className="px-4 py-2.5 font-medium">任务</th>
                    <th className="px-3 py-2.5 font-medium">状态</th>
                    <th className="px-3 py-2.5 font-medium">验证模式</th>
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
                        </Link>
                        <div className="mt-0.5">
                          <ShortId id={engagement.id} label="任务 ID" className="text-[11px]" />
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <StatusPill status={engagement.status} />
                      </td>
                      <td className="px-3 py-3">
                        <Badge tone={operationModeTone(engagement.operation_mode)}>
                          {operationModeLabel(engagement.operation_mode)}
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
                              title="导出 .nmx 任务包"
                              aria-label={`导出 ${engagement.name} 任务包`}
                            >
                              导出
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
              共 {engagements.length} 个渗透任务 · 支持 .nmx 任务包导出与导入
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
