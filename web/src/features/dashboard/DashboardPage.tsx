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
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { ShortId } from '@/components/ui/ShortId'
import { StatusPill } from '@/components/ui/StatusPill'
import { TokenUsage } from '@/components/ui/TokenUsage'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { operationModeLabel } from '@/lib/labels'
import { formatRelativeTime } from '@/lib/format'

interface MetricCardProps {
  label: string
  value: string
  hint?: string
  icon: LucideIcon
}

function MetricCard({ label, value, hint, icon: Icon }: MetricCardProps) {
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-xl border border-slate-200/80 bg-white px-4 py-3.5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[13px] text-slate-600">{label}</p>
        <Icon className="size-4 text-slate-400" aria-hidden="true" />
      </div>
      <p className="text-[22px] leading-none font-semibold text-slate-900 tabular-nums">{value}</p>
      {hint ? <p className="truncate text-[12px] text-slate-600">{hint}</p> : null}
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
      <div className="flex w-full flex-col gap-5 p-6">
        <PageHeader
          title="总览"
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
            <section aria-label="关键指标" className="grid grid-cols-2 gap-3 md:grid-cols-5">
              <MetricCard
                label="渗透任务"
                value={`${overview.engagements.running}/${overview.engagements.total}`}
                hint={`运行中 / 总数 · 草稿 ${overview.engagements.draft}`}
                icon={Swords}
              />
              <MetricCard
                label="已确认漏洞"
                value={String(overview.findings.confirmed)}
                hint={`共 ${overview.findings.total} 条 · 待确认 ${overview.findings.triaging}`}
                icon={Bug}
              />
              <MetricCard
                label="全局资产"
                value={String(overview.assets.total)}
                hint="工作空间内全部资产"
                icon={Boxes}
              />
              <MetricCard
                label="复测脚本"
                value={`${overview.playbooks.verified}/${overview.playbooks.total}`}
                hint="已验证 / 总数"
                icon={BookOpen}
              />
              <MetricCard
                label="扫描节点"
                value={`${overview.runners.online}/${overview.runners.total}`}
                hint="在线 / 总数"
                icon={Cpu}
              />
            </section>

            <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
              <section
                aria-labelledby="recent-engagements"
                className="overflow-hidden rounded-xl border border-slate-200/80 bg-white lg:col-span-2"
              >
                <div className="flex items-center justify-between gap-3 border-b border-slate-200/70 px-4 py-3">
                  <h2 id="recent-engagements" className="text-[15px] font-semibold text-slate-900">
                    最近的渗透任务
                  </h2>
                  <Link
                    to="/engagements"
                    className="text-[13px] text-slate-600 transition-colors hover:text-slate-900"
                  >
                    查看全部
                  </Link>
                </div>
                {(overview.recent_engagements ?? []).length === 0 ? (
                  <div className="p-6">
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
                  </div>
                ) : (
                  <ul className="divide-y divide-slate-200/70">
                    {(overview.recent_engagements ?? []).map((engagement) => (
                      <li
                        key={engagement.id}
                        className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 transition-colors duration-150 hover:bg-slate-50"
                      >
                        <div className="min-w-0 flex-1">
                          <Link to="/engagements/$eid" params={{ eid: engagement.id }} className="block min-w-0">
                            <span className="block truncate text-[14px] font-medium text-slate-900 hover:text-slate-600">
                              {engagement.name}
                            </span>
                          </Link>
                          <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[12px] text-slate-600">
                            <ShortId id={engagement.id} label="任务 ID" />
                            <span>· 创建于 {formatRelativeTime(engagement.created_at)}</span>
                          </div>
                        </div>
                        <Badge tone="neutral">{operationModeLabel(engagement.operation_mode)}</Badge>
                        <StatusPill status={engagement.status} />
                        <span className="w-[210px] shrink-0 text-right">
                          <TokenUsage
                            usage={engagement.token_usage}
                            className="text-[12px]"
                          />
                        </span>
                        <span className="w-20 text-right text-[12px] text-slate-600">
                          {formatRelativeTime(engagement.updated_at)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section aria-labelledby="health-heading" className="flex flex-col gap-4">
                <div
                  id="health-heading"
                  className="overflow-hidden rounded-xl border border-slate-200/80 bg-white"
                >
                  <h2 className="border-b border-slate-200/70 px-4 py-3 text-[15px] font-semibold text-slate-900">
                    服务健康
                  </h2>
                  <div className="flex flex-col divide-y divide-slate-200/70">
                    <div className="flex items-center gap-2.5 px-4 py-3">
                      <span
                        className={`size-2 rounded-full ${healthOk ? 'bg-emerald-500' : healthQuery.isPending ? 'bg-slate-300' : 'bg-red-500'}`}
                        aria-hidden="true"
                      />
                      <div className="min-w-0 flex-1">
                        <p className="text-[13px] font-medium text-slate-900">工作台前端</p>
                        <p className="font-mono text-[12px] text-slate-600">/healthz</p>
                      </div>
                      <span className="text-[13px] text-slate-600">
                        {healthQuery.isPending ? '检测中' : healthOk ? '在线' : '不可达'}
                      </span>
                    </div>
                    <div className="flex items-center gap-2.5 px-4 py-3">
                      <span
                        className={`size-2 rounded-full ${overviewQuery.isError ? 'bg-red-500' : 'bg-emerald-500'}`}
                        aria-hidden="true"
                      />
                      <div className="min-w-0 flex-1">
                        <p className="text-[13px] font-medium text-slate-900">控制面服务</p>
                        <p className="font-mono text-[12px] text-slate-600">/api/v1</p>
                      </div>
                      <span className="text-[13px] text-slate-600">
                        {overviewQuery.isError ? '不可达' : overviewQuery.isSuccess ? '在线' : '检测中'}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200/80 bg-white p-4">
                  <div className="flex items-center gap-2 text-[13px] font-semibold text-slate-900">
                    <Activity className="size-3.5 text-slate-500" aria-hidden="true" />
                    快捷操作
                  </div>
                  <div className="mt-2 flex flex-col gap-0.5">
                    <Link
                      to="/engagements"
                      search={{ new: '1' }}
                      className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-slate-700 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900"
                    >
                      <Plus className="size-3.5 text-slate-500" aria-hidden="true" />
                      新建渗透任务
                    </Link>
                    <Link
                      to="/engagements"
                      className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-slate-700 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900"
                    >
                      <Swords className="size-3.5 text-slate-500" aria-hidden="true" />
                      进入安全工作台
                    </Link>
                    <Link
                      to="/assets"
                      className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-slate-700 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900"
                    >
                      <Search className="size-3.5 text-slate-500" aria-hidden="true" />
                      高级筛选
                    </Link>
                  </div>
                </div>

                {overview.findings.confirmed > 0 ? (
                  <Notice
                    tone="danger"
                    actions={
                      <Link to="/findings" className="underline">
                        查看
                      </Link>
                    }
                  >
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
