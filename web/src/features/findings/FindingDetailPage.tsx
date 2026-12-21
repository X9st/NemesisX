import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from '@tanstack/react-router'
import { ArrowLeft, Bug, ExternalLink } from 'lucide-react'

import { listFindings } from '@/api/findings'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { FindingDetail } from '@/features/findings/FindingDetail'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'

/**
 * Standalone finding detail page (`/findings/:findingId`) with full-width
 * five-section Chinese report and side actions for triage/retest.
 */
export function FindingDetailPage() {
  const params = useParams({ strict: false }) as unknown as { findingId?: string }
  const findingId = typeof params.findingId === 'string' ? params.findingId : ''
  const workspaceId = useWorkspaceId()
  const navigate = useNavigate()

  const detailQuery = useQuery({
    queryKey: ['findings', 'detail', workspaceId, findingId],
    queryFn: async () => {
      const items = await listFindings(workspaceId ?? '')
      return items.find((item) => item.id === findingId) ?? null
    },
    enabled: Boolean(workspaceId && findingId),
  })

  const finding = detailQuery.data ?? null
  const goBack = (): void => {
    void navigate({ to: '/findings' })
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-5 p-6 lg:p-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={goBack}
            className="inline-flex items-center gap-1.5 rounded-lg px-1.5 py-1 text-[13px] font-medium text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
          >
            <ArrowLeft className="size-4" aria-hidden="true" />
            返回漏洞中心
          </button>
          {finding ? (
            <Link
              to="/engagements/$eid"
              params={{ eid: finding.engagement_id }}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200/80 bg-white px-2.5 py-1.5 text-[13px] font-medium text-ink-muted transition-colors duration-150 hover:border-line-strong hover:text-ink"
            >
              查看关联任务
              <ExternalLink className="size-3.5" aria-hidden="true" />
            </Link>
          ) : null}
        </div>

        {!workspaceId ? (
          <Notice tone="warn">
            尚未选择工作空间，请先前往设置 → 工作区选择或创建工作空间。
          </Notice>
        ) : detailQuery.isPending ? (
          <CenteredSpinner label="正在加载漏洞详情…" />
        ) : detailQuery.isError ? (
          <Notice tone="danger">漏洞详情加载失败：{errorMessage(detailQuery.error)}</Notice>
        ) : !finding ? (
          <EmptyState
            icon={<Bug className="size-4" aria-hidden="true" />}
            title="未找到该漏洞"
            description="该漏洞可能已被删除，或不属于当前工作空间。"
          />
        ) : (
          <FindingDetail finding={finding} onDeleted={goBack} />
        )}
      </div>
    </div>
  )
}
