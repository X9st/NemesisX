import { useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BookOpen } from 'lucide-react'

import { getPlaybook, listPlaybooks } from '@/api/playbooks'
import type { PlaybookOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { cn } from '@/components/ui/cn'
import { PlaybookEditor } from '@/features/playbooks/PlaybookEditor'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { retestResultLabel } from '@/lib/findingStatus'
import { playbookFormatLabel } from '@/lib/labels'
import { formatRelativeTime, shortId } from '@/lib/format'

export function PlaybooksPage() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canEdit = can('playbook:execute_retest')
  const [selectedId, setSelectedId] = useState<string | null>(null)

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

  const onSaved = (updated: PlaybookOut): void => {
    queryClient.setQueryData(['playbook', updated.id], updated)
    void queryClient.invalidateQueries({ queryKey: ['playbooks', workspaceId] })
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-full min-h-0 w-full flex-col gap-4 px-6 py-6 lg:px-8">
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
          <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
            <div className="min-h-0 overflow-y-auto rounded-lg border border-line bg-panel">
              <ul className="divide-y divide-line">
                {playbooks.map((playbook) => {
                  const active = playbook.id === selectedId
                  return (
                    <li key={playbook.id}>
                      <button
                        type="button"
                        onClick={() => setSelectedId(playbook.id)}
                        aria-pressed={active}
                        className={cn(
                          'flex w-full flex-col gap-1 px-3 py-2.5 text-left transition-colors duration-150',
                          active ? 'bg-accent-soft' : 'hover:bg-panel-raised',
                        )}
                      >
                        <span className="flex items-center gap-1.5">
                          <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-ink">
                            漏洞 {shortId(playbook.finding_id, 8)}
                          </span>
                          <Badge tone="neutral" mono>
                            v{playbook.version}
                          </Badge>
                          <Badge tone={playbook.is_verified ? 'ok' : 'warn'}>
                            {playbook.is_verified ? '已验证' : '未验证'}
                          </Badge>
                        </span>
                        <span className="flex items-center gap-1.5 font-mono text-[10px] text-ink-subtle">
                          <span>{playbookFormatLabel(playbook.format)}</span>
                          <span>·</span>
                          <span>
                            {playbook.last_run_status
                              ? retestResultLabel(playbook.last_run_status)
                              : '尚未复测'}
                          </span>
                          <span className="ml-auto">{formatRelativeTime(playbook.updated_at)}</span>
                        </span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            </div>

            <div className="min-h-[480px] overflow-hidden rounded-lg border border-line bg-panel">
              {selected ? (
                detailQuery.isPending && selectedId ? (
                  <CenteredSpinner label="正在加载脚本内容…" />
                ) : (
                  <PlaybookEditor playbook={selected} canEdit={canEdit} onSaved={onSaved} />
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
    </div>
  )
}
