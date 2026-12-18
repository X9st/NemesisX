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
      <div className="mx-auto flex h-full min-h-0 w-full max-w-6xl flex-col gap-4 px-6 py-6">
        <PageHeader
          eyebrow="Playbooks"
          title="确定性剧本库"
          description="管理 AI 自动编译或人工编写的 NemesisX YAML 剧本。保存将递增版本号并重置验证状态。"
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
          <Notice tone="danger">剧本列表加载失败：{errorMessage(playbooksQuery.error)}</Notice>
        ) : null}

        {workspaceId && playbooksQuery.isPending ? (
          <CenteredSpinner label="正在加载剧本…" />
        ) : null}

        {playbooksQuery.isSuccess && playbooks.length === 0 ? (
          <EmptyState
            icon={<BookOpen className="size-4" aria-hidden="true" />}
            title="还没有确定性剧本"
            description="当漏洞被确认后，控制面会自动编译 0-Token 复测剧本；也可以在漏洞详情中触发复测生成。"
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
                            {shortId(playbook.finding_id, 12)}
                          </span>
                          <Badge tone="neutral" mono>
                            v{playbook.version}
                          </Badge>
                          <Badge tone={playbook.is_verified ? 'ok' : 'warn'}>
                            {playbook.is_verified ? '已验证' : '未验证'}
                          </Badge>
                        </span>
                        <span className="flex items-center gap-1.5 font-mono text-[10px] text-ink-subtle">
                          <span>{playbook.format}</span>
                          <span>·</span>
                          <span>{playbook.last_run_status ?? '未运行'}</span>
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
                  <CenteredSpinner label="加载剧本内容…" />
                ) : (
                  <PlaybookEditor playbook={selected} canEdit={canEdit} onSaved={onSaved} />
                )
              ) : (
                <div className="flex h-full items-center justify-center p-6">
                  <EmptyState
                    title="选择左侧剧本开始编辑"
                    description="Monaco YAML 编辑器会加载剧本内容，保存时版本号递增且验证状态重置。"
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
