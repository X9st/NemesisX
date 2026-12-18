import { useState, type FormEvent } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { Check, Copy, Cpu, KeyRound } from 'lucide-react'

import { createRunnerToken, listRunners } from '@/api/runners'
import type { RunnerOut, RunnerTokenOut } from '@/api/types'
import { Badge, type Tone } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input, Textarea } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { parseKeyValueLines } from '@/features/engagements/CreateEngagementDialog'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime, formatRelativeTime } from '@/lib/format'

const STATUS_TONE: Record<string, Tone> = {
  ONLINE: 'ok',
  OFFLINE: 'neutral',
  DRAINING: 'warn',
}

function metricText(value: unknown, suffix = '%'): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(0)}${suffix}` : '—'
}

function textMetric(value: unknown): string {
  return typeof value === 'string' && value ? value : '—'
}

function RunnerCard({ runner }: { runner: RunnerOut }) {
  const online = runner.online || runner.status === 'ONLINE'
  return (
    <li className="flex flex-col gap-2 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`size-2 shrink-0 rounded-full ${online ? 'bg-ok' : 'bg-ink-subtle'}`}
          aria-hidden="true"
        />
        <span className="text-sm font-medium text-ink">{runner.name}</span>
        <Badge tone={STATUS_TONE[runner.status] ?? 'neutral'} mono>
          {runner.status}
        </Badge>
        <span className="ml-auto font-mono text-[11px] text-ink-subtle">
          心跳 {formatRelativeTime(runner.last_heartbeat_at)}
        </span>
      </div>

      <div className="flex flex-wrap gap-1">
        {Object.entries(runner.labels).length === 0 ? (
          <span className="text-[11px] text-ink-subtle">无标签</span>
        ) : (
          Object.entries(runner.labels).map(([key, value]) => (
            <Badge key={key} tone="neutral" mono>
              {key}={String(value)}
            </Badge>
          ))
        )}
      </div>

      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] sm:grid-cols-4">
        <div>
          <dt className="text-ink-subtle">CPU</dt>
          <dd className="font-mono text-ink-muted tabular-nums">{metricText(runner.metrics.cpu_percent)}</dd>
        </div>
        <div>
          <dt className="text-ink-subtle">内存</dt>
          <dd className="font-mono text-ink-muted tabular-nums">
            {metricText(runner.metrics.memory_percent)}
          </dd>
        </div>
        <div>
          <dt className="text-ink-subtle">活跃沙箱</dt>
          <dd className="font-mono text-ink-muted tabular-nums">
            {typeof runner.metrics.active_sandboxes === 'number'
              ? runner.metrics.active_sandboxes
              : '—'}
          </dd>
        </div>
        <div>
          <dt className="text-ink-subtle">Agent 版本</dt>
          <dd className="font-mono text-ink-muted">{textMetric(runner.metrics.agent_version)}</dd>
        </div>
      </dl>

      <p className="font-mono text-[10px] text-ink-subtle">
        {runner.id} · 网关 {textMetric(runner.metrics.gateway_addr)} · 注册于{' '}
        {formatDateTime(runner.created_at)}
      </p>
    </li>
  )
}

export function RunnersPage() {
  const workspaceId = useWorkspaceId()
  const { can } = usePermissions()
  const canManage = can('engagement:create_and_run')
  const [ttl, setTtl] = useState('30')
  const [labelsText, setLabelsText] = useState('')
  const [token, setToken] = useState<RunnerTokenOut | null>(null)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const runnersQuery = useQuery({
    queryKey: ['runners', workspaceId],
    queryFn: () => listRunners(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
    refetchInterval: 15_000,
  })

  const onCreateToken = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    setError(null)
    setCopied(false)
    const labels = parseKeyValueLines(labelsText)
    if (labels === null) {
      setError('预设标签格式错误，每行需为 key=value')
      return
    }
    const ttlMinutes = ttl.trim() ? Number(ttl) : 30
    if (!Number.isFinite(ttlMinutes) || ttlMinutes < 1 || ttlMinutes > 1440) {
      setError('有效期需为 1–1440 分钟之间的整数')
      return
    }
    setPending(true)
    try {
      const created = await createRunnerToken(workspaceId, {
        ttl_minutes: Math.floor(ttlMinutes),
        preset_labels: labels,
      })
      setToken(created)
      setCopied(false)
    } catch (err) {
      setError(errorMessage(err, '生成引导令牌失败'))
    } finally {
      setPending(false)
    }
  }

  const copyToken = (): void => {
    if (!token) {
      return
    }
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      void navigator.clipboard.writeText(token.token).then(() => setCopied(true))
    }
  }

  const runners = runnersQuery.data ?? []
  const host = typeof window !== 'undefined' ? window.location.hostname : '127.0.0.1'
  const cliCommand = token
    ? `nemesis-node --bootstrap-token ${token.token} --control-plane-addr ${host}:7443`
    : `nemesis-node --bootstrap-token <token> --control-plane-addr ${host}:7443`

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-6 py-6">
        <PageHeader
          eyebrow="Runners"
          title="执行节点"
          description="分布式 nemesis-node 节点状态、负载与一次性 Bootstrap Token 签发。"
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

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
          <section aria-label="节点列表" className="flex flex-col gap-3">
            {runnersQuery.isError ? (
              <Notice tone="danger">节点列表加载失败：{errorMessage(runnersQuery.error)}</Notice>
            ) : null}
            {workspaceId && runnersQuery.isPending ? (
              <CenteredSpinner label="正在加载执行节点…" />
            ) : null}
            {runnersQuery.isSuccess && runners.length === 0 ? (
              <EmptyState
                icon={<Cpu className="size-4" aria-hidden="true" />}
                title="还没有注册的执行节点"
                description="在右侧生成一次性 Bootstrap Token，然后在目标主机上启动 nemesis-node。"
              />
            ) : null}
            {runners.length > 0 ? (
              <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
                {runners.map((runner) => (
                  <RunnerCard key={runner.id} runner={runner} />
                ))}
              </ul>
            ) : null}
          </section>

          <section aria-label="生成引导令牌" className="flex flex-col gap-3">
            <div className="rounded-lg border border-line bg-panel p-4">
              <h2 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
                <KeyRound className="size-3.5 text-accent" aria-hidden="true" />
                生成 Bootstrap Token
              </h2>
              <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                令牌明文仅显示一次。节点使用它换取 mTLS 证书并接入控制面。
              </p>

              {!canManage ? (
                <div className="mt-3">
                  <Notice tone="warn">
                    当前角色没有 <span className="font-mono">engagement:create_and_run</span> 权限，无法签发令牌。
                  </Notice>
                </div>
              ) : (
                <form onSubmit={onCreateToken} className="mt-3 flex flex-col gap-3" noValidate>
                  <Field label="有效期（分钟）" htmlFor="runner-token-ttl" hint="1–1440">
                    <Input
                      id="runner-token-ttl"
                      type="number"
                      min={1}
                      max={1440}
                      value={ttl}
                      onChange={(event) => setTtl(event.target.value)}
                    />
                  </Field>
                  <Field label="预设标签" htmlFor="runner-token-labels" hint="每行 key=value">
                    <Textarea
                      id="runner-token-labels"
                      rows={2}
                      value={labelsText}
                      onChange={(event) => setLabelsText(event.target.value)}
                      placeholder={'region=cn-shenzhen\nsandbox=docker'}
                    />
                  </Field>
                  {error ? <Notice tone="danger">{error}</Notice> : null}
                  <Button
                    type="submit"
                    variant="primary"
                    loading={pending}
                    disabled={!workspaceId}
                    icon={<KeyRound className="size-3.5" aria-hidden="true" />}
                  >
                    生成令牌
                  </Button>
                </form>
              )}
            </div>

            {token ? (
              <div className="rounded-lg border border-ok/40 bg-ok/10 p-4">
                <p className="text-xs font-medium text-ok">令牌已生成（仅显示一次）</p>
                <div className="mt-2 flex items-start gap-2">
                  <code className="min-w-0 flex-1 rounded-md border border-line bg-canvas px-2 py-1.5 font-mono text-[11px] break-all text-ink">
                    {token.token}
                  </code>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={
                      copied ? (
                        <Check className="size-3" aria-hidden="true" />
                      ) : (
                        <Copy className="size-3" aria-hidden="true" />
                      )
                    }
                    onClick={copyToken}
                  >
                    {copied ? '已复制' : '复制'}
                  </Button>
                </div>
                <p className="mt-2 font-mono text-[11px] text-ink-muted">
                  过期时间：{formatDateTime(token.expires_at)}
                </p>
                <p className="mt-3 text-[11px] text-ink-subtle">在节点主机上执行：</p>
                <pre className="mt-1 overflow-x-auto rounded-md border border-line bg-canvas p-2.5 font-mono text-[11px] leading-relaxed text-ink-muted">
                  {cliCommand}
                </pre>
              </div>
            ) : null}
          </section>
        </div>
      </div>
    </div>
  )
}
