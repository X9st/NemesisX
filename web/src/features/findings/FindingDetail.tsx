import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bug, RotateCcw } from 'lucide-react'

import { createRetest, listRetests, updateFindingStatus } from '@/api/findings'
import type { FindingOut, RetestOut } from '@/api/types'
import { Badge, type Tone } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Notice } from '@/components/ui/Notice'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { Spinner } from '@/components/ui/Spinner'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'
import {
  allowedTransitions,
  findingStatusLabel,
  findingStatusTone,
  severityTone,
} from '@/lib/findingStatus'
import type { FindingStatus } from '@/lib/enums'
import { formatDateTime, formatRelativeTime, shortId } from '@/lib/format'

const RETEST_RESULT_TONE: Record<string, Tone> = {
  STILL_VULNERABLE: 'danger',
  FIXED: 'ok',
  INCONCLUSIVE: 'warn',
  ERROR: 'danger',
}

const RETEST_RESULT_LABEL: Record<string, string> = {
  STILL_VULNERABLE: '仍存在漏洞',
  FIXED: '已修复',
  INCONCLUSIVE: '结论不确定',
  ERROR: '复测异常',
}

function RetestResultCard({ retest }: { retest: RetestOut }) {
  return (
    <div
      data-testid="retest-result"
      className="flex flex-col gap-1.5 rounded-md border border-line bg-canvas p-3 text-xs"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={RETEST_RESULT_TONE[retest.result] ?? 'neutral'} mono>
          {retest.result}
        </Badge>
        <span className="text-ink-muted">{RETEST_RESULT_LABEL[retest.result] ?? retest.result}</span>
        <Badge tone={retest.execution_mode === 'DETERMINISTIC_PLAYBOOK' ? 'ok' : 'warn'} mono>
          {retest.execution_mode}
        </Badge>
        <span className="ml-auto font-mono text-[11px] text-ink-subtle">
          token {retest.token_cost}
        </span>
      </div>
      {retest.reason ? <p className="leading-relaxed text-ink-muted">{retest.reason}</p> : null}
      {retest.replay ? (
        <p className="font-mono text-[11px] text-ink-subtle">
          重放：HTTP {retest.replay.status_code} · {retest.replay.method} {retest.replay.url}
          {retest.replay.blocked ? ' · 已拦截' : ''}
        </p>
      ) : null}
      <p className="font-mono text-[10px] text-ink-subtle">
        {formatDateTime(retest.created_at)} · {shortId(retest.id, 12)}
      </p>
    </div>
  )
}

interface FindingDetailProps {
  finding: FindingOut
  onUpdated?: () => void
}

export function FindingDetail({ finding, onUpdated }: FindingDetailProps) {
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canTriage = can('finding:triage_status')
  const canRetest = can('playbook:execute_retest')
  const [error, setError] = useState<string | null>(null)
  const [transitioning, setTransitioning] = useState<string | null>(null)
  const [retestMode, setRetestMode] = useState<string | null>(null)
  const [latestRetest, setLatestRetest] = useState<RetestOut | null>(null)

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
      setError(errorMessage(err, '状态流转失败'))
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
      setError(errorMessage(err, '复测失败'))
    } finally {
      setRetestMode(null)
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
            <Badge tone={severityTone(finding.severity)} mono>
              {finding.severity}
            </Badge>
            <Badge tone={findingStatusTone(finding.status)}>
              {findingStatusLabel(finding.status)}
            </Badge>
            <Badge tone="neutral" mono>
              {finding.vuln_class}
            </Badge>
            {finding.cvss_score !== null ? (
              <Badge tone="neutral" mono>
                CVSS {finding.cvss_score.toFixed(1)}
              </Badge>
            ) : null}
          </div>
          <h2 className="mt-2 text-sm leading-snug font-semibold text-ink">{finding.title}</h2>
          <p className="mt-1 font-mono text-[11px] text-ink-subtle">
            资产 {shortId(finding.asset_id, 12)} · 战役 {shortId(finding.engagement_id, 12)} · 更新于{' '}
            {formatRelativeTime(finding.updated_at)}
          </p>
        </header>

        {error ? <Notice tone="danger">{error}</Notice> : null}

        <section>
          <h3 className="text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">漏洞描述</h3>
          <div className="mt-2 rounded-md border border-line bg-canvas p-3">
            <SanitizedMarkdown
              markdown={finding.description_md}
              emptyText="暂无描述（等待 AI 补充或人工填写）。"
            />
          </div>
        </section>

        <section>
          <h3 className="text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">修复建议</h3>
          <div className="mt-2 rounded-md border border-line bg-canvas p-3">
            <SanitizedMarkdown
              markdown={finding.remediation_md}
              emptyText="暂无修复建议。"
            />
          </div>
        </section>

        <section>
          <h3 className="text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">状态流转</h3>
          {transitions.length === 0 ? (
            <p className="mt-2 text-xs text-ink-subtle">当前状态没有可用的后续流转。</p>
          ) : (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {transitions.map((next) => (
                <Button
                  key={next}
                  size="sm"
                  loading={transitioning === next}
                  disabled={!canTriage}
                  title={canTriage ? undefined : '需要 finding:triage_status 权限'}
                  onClick={() => void onTransition(next)}
                >
                  标记为{findingStatusLabel(next)}
                </Button>
              ))}
            </div>
          )}
          {!canTriage ? (
            <p className="mt-1.5 text-[11px] text-ink-subtle">
              当前角色没有 <span className="font-mono">finding:triage_status</span> 权限，无法流转状态。
            </p>
          ) : null}
        </section>

        <section>
          <h3 className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">
            <RotateCcw className="size-3" aria-hidden="true" />
            复测
          </h3>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Button
              size="sm"
              variant="primary"
              loading={retestMode === 'deterministic'}
              disabled={!canRetest || retestMode !== null}
              title={canRetest ? undefined : '需要 playbook:execute_retest 权限'}
              onClick={() => void onRetest('deterministic')}
            >
              0-Token 剧本复测
            </Button>
            <Button
              size="sm"
              loading={retestMode === 'ai'}
              disabled={!canRetest || retestMode !== null}
              title={canRetest ? undefined : '需要 playbook:execute_retest 权限'}
              onClick={() => void onRetest('ai')}
            >
              AI 兜底复测
            </Button>
            <Button
              size="sm"
              variant="ghost"
              loading={retestMode === 'auto'}
              disabled={!canRetest || retestMode !== null}
              title={canRetest ? undefined : '需要 playbook:execute_retest 权限'}
              onClick={() => void onRetest('auto')}
            >
              自动选择
            </Button>
          </div>
          {!canRetest ? (
            <p className="mt-1.5 text-[11px] text-ink-subtle">
              当前角色没有 <span className="font-mono">playbook:execute_retest</span> 权限。
            </p>
          ) : null}

          {shownRetest ? (
            <div className="mt-3">
              <p className="mb-1.5 text-[11px] text-ink-subtle">最近一次复测</p>
              <RetestResultCard retest={shownRetest} />
            </div>
          ) : null}
        </section>

        <section>
          <h3 className="flex items-center justify-between text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">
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
                  <li key={item.id} className="flex items-center gap-2 px-3 py-2 text-[11px]">
                    <Badge tone={RETEST_RESULT_TONE[item.result] ?? 'neutral'} mono>
                      {item.result}
                    </Badge>
                    <span className="font-mono text-ink-subtle">{item.execution_mode}</span>
                    <span className="ml-auto font-mono text-ink-subtle">
                      {item.token_cost} tok · {formatRelativeTime(item.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
