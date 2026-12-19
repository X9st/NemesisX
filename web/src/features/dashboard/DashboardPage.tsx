import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import {
  Activity,
  BookOpen,
  Boxes,
  Bug,
  CircleCheck,
  Cpu,
  OctagonX,
  Plus,
  Search,
  Swords,
  type LucideIcon,
} from 'lucide-react'

import { fetchWorkbenchHealth, type HealthResponse } from '@/api/health'
import { fetchOverview } from '@/api/workspaces'
import { Badge } from '@/components/ui/Badge'
import { buttonClass } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { PageHeader, SectionHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { ShortId } from '@/components/ui/ShortId'
import { StatusPill } from '@/components/ui/StatusPill'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { operationModeLabel, operationModeTone } from '@/lib/labels'
import { formatRelativeTime, summarizeTokens } from '@/lib/format'

interface MetricCardProps {
  label: string
  value: string
  hint?: string
  icon: LucideIcon
  tone?: 'default' | 'ok' | 'warn' | 'danger'
}

const METRIC_TONE: Record<NonNullable<MetricCardProps['tone']>, string> = {
  default: 'text-ink-muted',
  ok: 'text-ok',
  warn: 'text-warn',
  danger: 'text-danger',
}

function MetricCard({ label, value, hint, icon: Icon, tone = 'default' }: MetricCardProps) {
  return (
    <div className="flex flex-col gap-2 px-4 py-3.5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[13px] tracking-wide text-ink-subtle">{label}</p>
        <Icon className={`size-3.5 ${METRIC_TONE[tone]}`} aria-hidden="true" />
      </div>
      <p className="font-mono text-xl leading-none font-semibold text-ink tabular-nums">{value}</p>
      {hint ? <p className="text-[13px] text-ink-subtle">{hint}</p> : null}
    </div>
  )
}

export function DashboardPage() {
  const workspaceId = useWorkspaceId()

  const overviewQuery = useQuery({
    queryKey: ['overview', workspaceId],
    queryFn: () => fetchOverview(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
    refetchInterval: 30_000,
  })

  const healthQuery = useQuery<HealthResponse>({
    queryKey: ['healthz', 'workbench'],
    queryFn: ({ signal }) => fetchWorkbenchHealth(signal),
    refetchInterval: 30_000,
  })

  const healthOk = healthQuery.data?.status === 'ok'
  const overview = overviewQuery.data

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-6 px-6 py-8 lg:px-10">
        <PageHeader
          title="总览"
          description="安全态势、进行中的渗透任务与扫描节点状态一览。"
          actions={
            <>
              <Link
                to="/engagements"
                search={{ new: '1' }}
                className={buttonClass('primary')}
              >
                <Plus className="size-3.5" aria-hidden="true" />
                新建渗透任务
              </Link>
              <Link to="/assets" className={buttonClass('secondary')}>
                <Search className="size-3.5" aria-hidden="true" />
                高级筛选
              </Link>
            </>
          }
        />

        {!workspaceId ? (
          <Notice tone="warn">
            尚未选择工作空间。请前往{' '}
            <Link to="/settings" className="underline">
              设置 → 工作区
            </Link>{' '}
            创建工作空间后再开始评估。
          </Notice>
        ) : null}

        {overviewQuery.isError ? (
          <Notice tone="danger">
            概览数据加载失败：{errorMessage(overviewQuery.error)}
          </Notice>
        ) : null}

        {workspaceId && overviewQuery.isPending ? (
          <CenteredSpinner label="正在加载概览…" />
        ) : null}

        {overview ? (
          <>
            <section
              aria-label="关键指标"
              className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line bg-line md:grid-cols-5"
            >
              <div className="bg-panel">
                <MetricCard
                  label="渗透任务"
                  value={`${overview.engagements.running}/${overview.engagements.total}`}
                  hint={`运行中 / 总数 · 草稿 ${overview.engagements.draft}`}
                  icon={Swords}
                />
              </div>
              <div className="bg-panel">
                <MetricCard
                  label="已确认漏洞"
                  value={String(overview.findings.confirmed)}
                  hint={`共 ${overview.findings.total} 条 · 待确认 ${overview.findings.triaging}`}
                  icon={Bug}
                  tone={overview.findings.confirmed > 0 ? 'danger' : 'default'}
                />
              </div>
              <div className="bg-panel">
                <MetricCard
                  label="全局资产"
                  value={String(overview.assets.total)}
                  hint="工作空间内全部资产"
                  icon={Boxes}
                />
              </div>
              <div className="bg-panel">
                <MetricCard
                  label="复测脚本"
                  value={`${overview.playbooks.verified}/${overview.playbooks.total}`}
                  hint="已验证 / 总数"
                  icon={BookOpen}
                  tone={overview.playbooks.verified > 0 ? 'ok' : 'default'}
                />
              </div>
              <div className="bg-panel">
                <MetricCard
                  label="扫描节点"
                  value={`${overview.runners.online}/${overview.runners.total}`}
                  hint="在线 / 总数"
                  icon={Cpu}
                  tone={overview.runners.total > 0 && overview.runners.online === 0 ? 'warn' : 'ok'}
                />
              </div>
            </section>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
              <section className="lg:col-span-2" aria-labelledby="recent-engagements">
                <SectionHeader
                  title="最近的渗透任务"
                  description="点击进入安全工作台继续探索"
                  actions={
                    <Link
                      to="/engagements"
                      className="text-xs text-accent transition-colors duration-150 hover:underline"
                    >
                      查看全部
                    </Link>
                  }
                />
                <div id="recent-engagements" className="mt-3">
                  {(overview.recent_engagements ?? []).length === 0 ? (
                    <EmptyState
                      icon={<Swords className="size-4" aria-hidden="true" />}
                      title="还没有渗透任务"
                      description="创建第一个渗透任务，选择验证模式与目标扫描节点后即可开始。"
                      action={
                        <Link
                          to="/engagements"
                          search={{ new: '1' }}
                          className={buttonClass('primary', 'sm')}
                        >
                          新建渗透任务
                        </Link>
                      }
                    />
                  ) : (
                    <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
                      {(overview.recent_engagements ?? []).map((engagement) => (
                        <li
                          key={engagement.id}
                          className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 transition-colors duration-150 hover:bg-panel-raised"
                        >
                          <div className="min-w-0 flex-1">
                            <Link
                              to="/engagements/$eid"
                              params={{ eid: engagement.id }}
                              className="block min-w-0"
                            >
                              <span className="block truncate text-sm font-medium text-ink hover:text-accent">
                                {engagement.name}
                              </span>
                            </Link>
                            <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 font-mono text-[13px] text-ink-subtle">
                              <ShortId id={engagement.id} label="任务 ID" />
                              <span>· 创建于 {formatRelativeTime(engagement.created_at)}</span>
                            </div>
                          </div>
                          <Badge tone={operationModeTone(engagement.operation_mode)}>
                            {operationModeLabel(engagement.operation_mode)}
                          </Badge>
                          <StatusPill status={engagement.status} />
                          <span className="w-24 text-right font-mono text-[13px] text-ink-subtle">
                            {summarizeTokens(engagement.token_usage)} tok
                          </span>
                          <span className="w-20 text-right text-[13px] text-ink-subtle">
                            {formatRelativeTime(engagement.updated_at)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </section>

              <section aria-labelledby="health-heading" className="flex flex-col gap-3">
                <SectionHeader title="服务健康" description="控制面与工作台探测" />
                <div
                  id="health-heading"
                  className="flex flex-col divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel"
                >
                  <div className="flex items-center gap-2.5 px-4 py-3">
                    <span
                      className={`size-2 rounded-full ${healthOk ? 'bg-ok' : healthQuery.isPending ? 'bg-ink-subtle' : 'bg-danger'}`}
                      aria-hidden="true"
                    />
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium text-ink">工作台前端</p>
                      <p className="font-mono text-[13px] text-ink-subtle">/healthz</p>
                    </div>
                    <span className="text-[13px] text-ink-muted">
                      {healthQuery.isPending ? '检测中' : healthOk ? '在线' : '不可达'}
                    </span>
                  </div>
                  <div className="flex items-center gap-2.5 px-4 py-3">
                    <span
                      className={`size-2 rounded-full ${overviewQuery.isError ? 'bg-danger' : 'bg-ok'}`}
                      aria-hidden="true"
                    />
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium text-ink">控制面服务</p>
                      <p className="font-mono text-[13px] text-ink-subtle">/api/v1</p>
                    </div>
                    <span className="text-[13px] text-ink-muted">
                      {overviewQuery.isError ? '不可达' : overviewQuery.isSuccess ? '在线' : '检测中'}
                    </span>
                  </div>
                </div>

                <div className="rounded-lg border border-line bg-panel p-4">
                  <div className="flex items-center gap-2 text-xs font-medium text-ink">
                    <Activity className="size-3.5 text-accent" aria-hidden="true" />
                    快捷操作
                  </div>
                  <div className="mt-3 flex flex-col gap-2">
                    <Link
                      to="/engagements"
                      search={{ new: '1' }}
                      className="flex items-center gap-2 rounded-md border border-line bg-panel-raised px-3 py-2 text-xs text-ink transition-colors duration-150 hover:border-line-strong"
                    >
                      <Plus className="size-3.5 text-ink-subtle" aria-hidden="true" />
                      新建渗透任务
                    </Link>
                    <Link
                      to="/engagements"
                      className="flex items-center gap-2 rounded-md border border-line bg-panel-raised px-3 py-2 text-xs text-ink transition-colors duration-150 hover:border-line-strong"
                    >
                      <Swords className="size-3.5 text-ink-subtle" aria-hidden="true" />
                      进入安全工作台
                    </Link>
                    <Link
                      to="/assets"
                      className="flex items-center gap-2 rounded-md border border-line bg-panel-raised px-3 py-2 text-xs text-ink transition-colors duration-150 hover:border-line-strong"
                    >
                      <Search className="size-3.5 text-ink-subtle" aria-hidden="true" />
                      高级筛选
                    </Link>
                  </div>
                </div>

                {overview.findings.confirmed > 0 ? (
                  <Notice tone="danger" actions={<Link to="/findings" className="underline">查看</Link>}>
                    <span className="inline-flex items-center gap-1">
                      <OctagonX className="size-3" aria-hidden="true" />
                      有 {overview.findings.confirmed} 条漏洞已确认，建议尽快复测或修复。
                    </span>
                  </Notice>
                ) : overview.findings.total > 0 ? (
                  <Notice tone="ok">
                    <span className="inline-flex items-center gap-1">
                      <CircleCheck className="size-3" aria-hidden="true" />
                      当前无已确认的高风险漏洞。
                    </span>
                  </Notice>
                ) : null}
              </section>
            </div>
          </>
        ) : null}
      </div>
    </div>
  )
}
