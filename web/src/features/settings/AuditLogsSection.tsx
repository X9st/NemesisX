import { useQuery } from '@tanstack/react-query'
import { ScrollText } from 'lucide-react'

import { listAuditLogs } from '@/api/settings'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { Notice } from '@/components/ui/Notice'
import { Spinner } from '@/components/ui/Spinner'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime, shortId } from '@/lib/format'

export function AuditLogsSection() {
  const workspaceId = useWorkspaceId()
  const { can } = usePermissions()
  const canRead = can('audit:read')

  const logsQuery = useQuery({
    queryKey: ['audit-logs', workspaceId],
    queryFn: () => listAuditLogs(workspaceId ?? '', { limit: 100, offset: 0 }),
    enabled: Boolean(workspaceId) && canRead,
  })

  if (!canRead) {
    return (
      <Notice tone="warn">
        当前角色没有 <span className="font-mono">audit:read</span> 权限，无法查看审计日志。
      </Notice>
    )
  }

  const logs = logsQuery.data ?? []

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 text-xs font-semibold text-ink">
          <ScrollText className="size-3.5 text-accent" aria-hidden="true" />
          审计日志（最近 100 条）
        </h3>
        <span className="font-mono text-[11px] text-ink-subtle">{logs.length} 条</span>
      </div>

      {logsQuery.isPending ? <Spinner label="加载审计日志…" /> : null}
      {logsQuery.isError ? (
        <Notice tone="danger">审计日志加载失败：{errorMessage(logsQuery.error)}</Notice>
      ) : null}
      {logsQuery.isSuccess && logs.length === 0 ? (
        <EmptyState title="暂无审计记录" description="成员变更、凭证访问、模式切换等敏感操作都会记录在此。" />
      ) : null}

      {logs.length > 0 ? (
        <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
          {logs.map((log) => {
            const hasSnapshots = log.before_snapshot !== null || log.after_snapshot !== null
            return (
              <li key={log.id} className="flex flex-col gap-1 px-4 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent" mono>
                    {log.action}
                  </Badge>
                  <span className="text-xs text-ink-muted">
                    {log.resource_type}
                    {log.resource_id ? ` · ${shortId(log.resource_id, 12)}` : ''}
                  </span>
                  <span className="ml-auto font-mono text-[11px] text-ink-subtle">
                    {formatDateTime(log.created_at)}
                  </span>
                </div>
                <p className="font-mono text-[11px] text-ink-subtle">
                  操作者 {shortId(log.actor_user_id, 12) || 'system'} · IP {log.actor_ip ?? '—'} · 日志{' '}
                  {shortId(log.id, 12)}
                </p>
                {hasSnapshots ? (
                  <details className="mt-1">
                    <summary className="cursor-pointer text-[11px] text-ink-muted hover:text-ink">
                      查看变更快照
                    </summary>
                    <div className="mt-1.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <div>
                        <p className="mb-1 text-[10px] text-ink-subtle">before</p>
                        <JsonBlock value={log.before_snapshot} maxHeightClass="max-h-32" />
                      </div>
                      <div>
                        <p className="mb-1 text-[10px] text-ink-subtle">after</p>
                        <JsonBlock value={log.after_snapshot} maxHeightClass="max-h-32" />
                      </div>
                    </div>
                  </details>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : null}
    </div>
  )
}
