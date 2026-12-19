import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bug, Pencil, RotateCcw, Trash2 } from 'lucide-react'

import { createRetest, deleteFinding, listRetests, updateFindingStatus } from '@/api/findings'
import type { FindingOut, RetestOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Notice } from '@/components/ui/Notice'
import { ShortId } from '@/components/ui/ShortId'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { Spinner } from '@/components/ui/Spinner'
import { FindingEditDrawer } from '@/features/findings/FindingEditDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'
import {
  allowedTransitions,
  findingStatusLabel,
  findingStatusTone,
  retestExecutionLabel,
  retestExecutionTone,
  retestResultLabel,
  retestResultTone,
  SEVERITY_LABEL,
  severityTone,
} from '@/lib/findingStatus'
import type { FindingStatus } from '@/lib/enums'
import { formatDateTime, formatRelativeTime } from '@/lib/format'
import { blockReasonLabel, vulnClassLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

function RetestResultCard({ retest }: { retest: RetestOut }) {
  return (
    <div
      data-testid="retest-result"
      className="flex flex-col gap-1.5 rounded-md border border-line bg-canvas p-3 text-xs"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={retestResultTone(retest.result)}>{retestResultLabel(retest.result)}</Badge>
        <Badge tone={retestExecutionTone(retest.execution_mode)}>
          {retestExecutionLabel(retest.execution_mode)}
        </Badge>
        <span className="ml-auto font-mono text-[13px] text-ink-subtle">
          Token 消耗 {retest.token_cost}
        </span>
      </div>
      {retest.reason ? <p className="leading-relaxed text-ink-muted">{retest.reason}</p> : null}
      {retest.replay ? (
        <p className="font-mono text-[13px] text-ink-subtle">
          重放结果：HTTP {retest.replay.status_code} · {retest.replay.method} {retest.replay.url}
          {retest.replay.blocked
            ? ` · 已被安全护栏拦截${retest.replay.block_reason ? `（${blockReasonLabel(retest.replay.block_reason)}）` : ''}`
            : ''}
        </p>
      ) : null}
      <p className="flex items-center gap-1 font-mono text-[12px] text-ink-subtle">
        <span>{formatDateTime(retest.created_at)} · 复测 ID</span>
        <ShortId id={retest.id} label="复测 ID" />
      </p>
    </div>
  )
}

interface FindingDetailProps {
  finding: FindingOut
  onUpdated?: () => void
  onDeleted?: () => void
}

export function FindingDetail({ finding, onUpdated, onDeleted }: FindingDetailProps) {
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canTriage = can('finding:triage_status')
  const canRetest = can('playbook:execute_retest')
  const [error, setError] = useState<string | null>(null)
  const [transitioning, setTransitioning] = useState<string | null>(null)
  const [retestMode, setRetestMode] = useState<string | null>(null)
  const [latestRetest, setLatestRetest] = useState<RetestOut | null>(null)
  const [editOpen, setEditOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const retestsQuery = useQuery({
    queryKey: ['retests', finding.id],
    queryFn: () => listRetests(finding.id),
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['findings'] })
    await queryClient.invalidateQueries({ queryKey: ['retests', finding.id] })
    onUpdated?.()
  }

  const onTransition = async (status: FindingStatus): Promise<void> => {
    setTransitioning(status)
    setError(null)
    try {
      await updateFindingStatus(finding.id, status)
      await refresh()
    } catch (err) {
      setError(errorMessage(err, '更新漏洞状态失败'))
    } finally {
      setTransitioning(null)
    }
  }

  const onRetest = async (mode: 'deterministic' | 'ai' | 'auto'): Promise<void> => {
    setRetestMode(mode)
    setError(null)
    try {
      const result = await createRetest(finding.id, { mode })
      setLatestRetest(result)
      await refresh()
    } catch (err) {
      setError(errorMessage(err, '漏洞复测失败'))
    } finally {
      setRetestMode(null)
    }
  }

  const onConfirmDelete = async (): Promise<void> => {
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteFinding(finding.id)
      await queryClient.invalidateQueries({ queryKey: ['findings'] })
      await queryClient.invalidateQueries({ queryKey: ['playbooks'] })
      await queryClient.invalidateQueries({ queryKey: ['overview'] })
      toast.success(`已删除漏洞「${finding.title}」`)
      setDeleteOpen(false)
      onDeleted?.()
    } catch (err) {
      setDeleteError(errorMessage(err, '删除漏洞失败'))
    } finally {
      setDeleting(false)
    }
  }

  const transitions = allowedTransitions(finding.status)
  const history = retestsQuery.data ?? []
  const shownRetest = latestRetest ?? history[0] ?? null

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto">
      <div className="flex flex-col gap-4 p-4">
        <header>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone={severityTone(finding.severity)}>
              {SEVERITY_LABEL[finding.severity]}
            </Badge>
            <Badge tone={findingStatusTone(finding.status)}>
              {findingStatusLabel(finding.status)}
            </Badge>
            <Badge tone="neutral">
              {vulnClassLabel(finding.vuln_class)}
            </Badge>
            {finding.cvss_score !== null ? (
              <Badge tone="neutral" mono>
                CVSS {finding.cvss_score.toFixed(1)}
              </Badge>
            ) : null}
            {canTriage ? (
              <span className="ml-auto flex items-center gap-1">
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Pencil className="size-3" aria-hidden="true" />}
                  onClick={() => setEditOpen(true)}
                >
                  编辑
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  icon={<Trash2 className="size-3" aria-hidden="true" />}
                  onClick={() => {
                    setDeleteError(null)
                    setDeleteOpen(true)
                  }}
                >
                  删除
                </Button>
              </span>
            ) : null}
          </div>
          <h2 className="mt-2 text-sm leading-snug font-semibold text-ink">{finding.title}</h2>
          <p className="mt-1 flex flex-wrap items-center gap-x-1.5 font-mono text-[13px] text-ink-subtle">
            <span className="inline-flex items-center gap-1">
              资产 <ShortId id={finding.asset_id} label="资产 ID" />
            </span>
            <span>·</span>
            <span className="inline-flex items-center gap-1">
              任务 <ShortId id={finding.engagement_id} label="任务 ID" />
            </span>
            <span>· 更新于 {formatRelativeTime(finding.updated_at)}</span>
          </p>
        </header>

        {error ? <Notice tone="danger">{error}</Notice> : null}

        <section>
          <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">漏洞描述</h3>
          <div className="mt-2 rounded-md border border-line bg-canvas p-3">
            <SanitizedMarkdown
              markdown={finding.description_md}
              emptyText="暂无描述（等待 AI 补充或人工填写）。"
            />
          </div>
        </section>

        <section>
          <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">修复建议</h3>
          <div className="mt-2 rounded-md border border-line bg-canvas p-3">
            <SanitizedMarkdown
              markdown={finding.remediation_md}
              emptyText="暂无修复建议。"
            />
          </div>
        </section>

        <section>
          <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle">处理状态</h3>
          {transitions.length === 0 ? (
            <p className="mt-2 text-xs text-ink-subtle">当前状态下没有可执行的状态变更。</p>
          ) : (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {transitions.map((next) => (
                <Button
                  key={next}
                  size="sm"
                  loading={transitioning === next}
                  disabled={!canTriage}
                  title={canTriage ? undefined : '需要漏洞状态管理权限'}
                  onClick={() => void onTransition(next)}
                >
                  标记为{findingStatusLabel(next)}
                </Button>
              ))}
            </div>
          )}
          {!canTriage ? (
            <p className="mt-1.5 text-[13px] text-ink-subtle">
              当前角色没有漏洞状态管理权限，无法更新处理状态。
            </p>
          ) : null}
        </section>

        <section>
          <h3 className="flex items-center gap-1.5 text-[13px] font-semibold tracking-wide text-ink-subtle">
            <RotateCcw className="size-3" aria-hidden="true" />
            漏洞复测
          </h3>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Button
              size="sm"
              variant="primary"
              loading={retestMode === 'deterministic'}
              disabled={!canRetest || retestMode !== null}
              title={canRetest ? undefined : '需要漏洞复测权限'}
              onClick={() => void onRetest('deterministic')}
            >
              PoC 脚本复测
            </Button>
            <Button
              size="sm"
              loading={retestMode === 'ai'}
              disabled={!canRetest || retestMode !== null}
              title={canRetest ? undefined : '需要漏洞复测权限'}
              onClick={() => void onRetest('ai')}
            >
              AI 自适应复测
            </Button>
            <Button
              size="sm"
              variant="ghost"
              loading={retestMode === 'auto'}
              disabled={!canRetest || retestMode !== null}
              title={canRetest ? undefined : '需要漏洞复测权限'}
              onClick={() => void onRetest('auto')}
            >
              自动选择
            </Button>
          </div>
          {!canRetest ? (
            <p className="mt-1.5 text-[13px] text-ink-subtle">
              当前角色没有漏洞复测权限。
            </p>
          ) : null}

          {shownRetest ? (
            <div className="mt-3">
              <p className="mb-1.5 text-[13px] text-ink-subtle">最近一次复测</p>
              <RetestResultCard retest={shownRetest} />
            </div>
          ) : null}
        </section>

        <section>
          <h3 className="flex items-center justify-between text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">
            <span>复测历史</span>
            {history.length > 0 ? <span className="font-mono normal-case">{history.length}</span> : null}
          </h3>
          <div className="mt-2">
            {retestsQuery.isPending ? (
              <Spinner label="加载复测历史…" />
            ) : retestsQuery.isError ? (
              <Notice tone="danger">复测历史加载失败：{errorMessage(retestsQuery.error)}</Notice>
            ) : history.length === 0 ? (
              <p className="flex items-center gap-1.5 text-xs text-ink-subtle">
                <Bug className="size-3" aria-hidden="true" />
                暂无复测记录
              </p>
            ) : (
              <ul className="divide-y divide-line overflow-hidden rounded-md border border-line">
                {history.map((item) => (
                  <li key={item.id} className="flex items-center gap-2 px-3 py-2 text-[13px]">
                    <Badge tone={retestResultTone(item.result)}>
                      {retestResultLabel(item.result)}
                    </Badge>
                    <span className="text-ink-subtle">{retestExecutionLabel(item.execution_mode)}</span>
                    <span className="ml-auto font-mono text-ink-subtle">
                      {item.token_cost} Token · {formatRelativeTime(item.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>
      <FindingEditDrawer
        open={editOpen}
        finding={finding}
        onClose={() => setEditOpen(false)}
        onSaved={() => {
          void refresh()
        }}
      />
      <ConfirmDialog
        open={deleteOpen}
        title="删除漏洞"
        description={
          <>
            确定删除漏洞「<span className="font-medium text-ink">{finding.title}</span>
            」吗？删除后该漏洞及其关联的复测脚本将从列表隐藏，历史复测记录保留在数据库中。
          </>
        }
        confirmLabel="确认删除"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void onConfirmDelete()}
        onClose={() => {
          if (!deleting) {
            setDeleteOpen(false)
            setDeleteError(null)
          }
        }}
      />
    </div>
  )
}
