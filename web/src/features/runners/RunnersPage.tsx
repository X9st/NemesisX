import { useState, type FormEvent } from 'react'
import { Link } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, Cpu, KeyRound, Pencil, Plus, Trash2 } from 'lucide-react'

import { createRunnerToken, deleteRunner, listRunners } from '@/api/runners'
import type { RunnerOut, RunnerTokenOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input } from '@/components/ui/Field'
import {
  KeyValueEditor,
  createKeyValueRow,
  keyValueRowsToRecord,
  type KeyValueRow,
} from '@/components/ui/KeyValueEditor'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { ShortId, copyToClipboard } from '@/components/ui/ShortId'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { RunnerEditDrawer } from '@/features/runners/RunnerEditDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime, formatRelativeTime } from '@/lib/format'
import { runnerStatusLabel, runnerStatusTone } from '@/lib/labels'
import { useAuthStore } from '@/stores/authStore'
import { toast } from '@/stores/toastStore'

function metricText(value: unknown, suffix = '%'): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(0)}${suffix}` : '—'
}

function textMetric(value: unknown): string {
  return typeof value === 'string' && value ? value : '—'
}

function effectiveStatus(runner: RunnerOut): 'ONLINE' | 'OFFLINE' | 'DRAINING' {
  if (runner.online) {
    return runner.status
  }
  return runner.status === 'DRAINING' ? 'DRAINING' : 'OFFLINE'
}

interface RunnerCardProps {
  runner: RunnerOut
  canManage: boolean
  onEdit: () => void
  onRequestRemove: () => void
}

function RunnerCard({ runner, canManage, onEdit, onRequestRemove }: RunnerCardProps) {
  const online = runner.online
  const status = effectiveStatus(runner)
  return (
    <li className="flex flex-col gap-2 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`size-2 shrink-0 rounded-full ${online ? 'bg-ok' : 'bg-ink-subtle'}`}
          aria-hidden="true"
        />
        <span className="text-sm font-medium text-ink">{runner.name}</span>
        <Badge tone={runnerStatusTone(status)}>{runnerStatusLabel(status)}</Badge>
        <span className="ml-auto flex items-center gap-2">
          <span className="font-mono text-[13px] text-ink-subtle">
            心跳 {formatRelativeTime(runner.last_heartbeat_at)}
          </span>
          {canManage ? (
            <>
              <Button
                size="sm"
                variant="ghost"
                icon={<Pencil className="size-3" aria-hidden="true" />}
                onClick={onEdit}
                aria-label={`编辑节点 ${runner.name}`}
              >
                编辑
              </Button>
              {!online ? (
                <Button
                  size="sm"
                  variant="danger"
                  icon={<Trash2 className="size-3" aria-hidden="true" />}
                  onClick={onRequestRemove}
                  aria-label={`移除节点 ${runner.name}`}
                >
                  移除
                </Button>
              ) : null}
            </>
          ) : null}
        </span>
      </div>

      <div className="flex flex-wrap gap-1">
        {Object.entries(runner.labels).length === 0 ? (
          <span className="text-[13px] text-ink-subtle">无标签</span>
        ) : (
          Object.entries(runner.labels).map(([key, value]) => (
            <Badge key={key} tone="neutral" mono>
              {key}={String(value)}
            </Badge>
          ))
        )}
      </div>

      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-[13px] sm:grid-cols-4">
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
          <dt className="text-ink-subtle">运行中沙箱</dt>
          <dd className="font-mono text-ink-muted tabular-nums">
            {typeof runner.metrics.active_sandboxes === 'number'
              ? runner.metrics.active_sandboxes
              : '—'}
          </dd>
        </div>
        <div>
          <dt className="text-ink-subtle">节点版本</dt>
          <dd className="font-mono text-ink-muted">{textMetric(runner.metrics.agent_version)}</dd>
        </div>
      </dl>

      <p className="flex flex-wrap items-center gap-x-1.5 font-mono text-[12px] text-ink-subtle">
        <ShortId id={runner.id} label="节点 ID" />
        <span>· 安全护栏 {textMetric(runner.metrics.gateway_addr)} · 接入于</span>
        <span>{formatDateTime(runner.created_at)}</span>
      </p>
    </li>
  )
}

export function RunnersPage() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const isSystemAdmin = useAuthStore((state) => state.user?.is_system_admin ?? false)
  const canManage = can('engagement:create_and_run')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [ttl, setTtl] = useState('30')
  const [labelRows, setLabelRows] = useState<KeyValueRow[]>([createKeyValueRow()])
  const [token, setToken] = useState<RunnerTokenOut | null>(null)
  const [copied, setCopied] = useState(false)
  const [drawerError, setDrawerError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [editTarget, setEditTarget] = useState<RunnerOut | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<RunnerOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const runnersQuery = useQuery({
    queryKey: ['runners', workspaceId],
    queryFn: () => listRunners(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
    refetchInterval: 15_000,
  })

  const openDrawer = (): void => {
    setTtl('30')
    setLabelRows([createKeyValueRow()])
    setToken(null)
    setCopied(false)
    setDrawerError(null)
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    setToken(null)
    setDrawerError(null)
    setCopied(false)
  }

  const onCreateToken = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    setDrawerError(null)
    setCopied(false)
    const ttlMinutes = ttl.trim() ? Number(ttl) : 30
    if (!Number.isFinite(ttlMinutes) || ttlMinutes < 1 || ttlMinutes > 1440) {
      setDrawerError('有效期需为 1–1440 分钟之间的整数')
      return
    }
    setPending(true)
    try {
      const created = await createRunnerToken(workspaceId, {
        ttl_minutes: Math.floor(ttlMinutes),
        preset_labels: keyValueRowsToRecord(labelRows),
      })
      setToken(created)
      setCopied(false)
    } catch (err) {
      setDrawerError(errorMessage(err, '生成节点接入密钥失败'))
    } finally {
      setPending(false)
    }
  }

  const copyToken = (): void => {
    if (!token) {
      return
    }
    void copyToClipboard(token.token).then((ok) => {
      if (ok) {
        setCopied(true)
      }
    })
  }

  const onRemoveRunner = async (): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteRunner(deleteTarget.id)
      await queryClient.invalidateQueries({ queryKey: ['runners', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      toast.success(`已移除扫描节点「${deleteTarget.name}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '移除扫描节点失败'))
    } finally {
      setDeleting(false)
    }
  }

  const runners = runnersQuery.data ?? []
  const onlineCount = runners.filter((runner) => runner.online).length
  const host = typeof window !== 'undefined' ? window.location.hostname : '127.0.0.1'
  const cliCommand = token
    ? `nemesis-node --bootstrap-token ${token.token} --control-plane-addr ${host}:7443`
    : `nemesis-node --bootstrap-token <token> --control-plane-addr ${host}:7443`

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-6 px-6 py-8 lg:px-10">
        <PageHeader
          title="扫描节点"
          description="管理执行扫描任务的节点，实时查看在线状态与负载，并签发一次性节点接入密钥。"
          actions={
            <Button
              variant="primary"
              icon={<Plus className="size-3.5" aria-hidden="true" />}
              disabled={!canManage || !workspaceId}
              title={canManage ? undefined : '当前角色没有节点管理权限'}
              onClick={openDrawer}
            >
              生成接入密钥
            </Button>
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

        {runnersQuery.isError ? (
          <Notice tone="danger">节点列表加载失败：{errorMessage(runnersQuery.error)}</Notice>
        ) : null}
        {workspaceId && runnersQuery.isPending ? (
          <CenteredSpinner label="正在加载扫描节点…" />
        ) : null}
        {runnersQuery.isSuccess && runners.length === 0 ? (
          <EmptyState
            icon={<Cpu className="size-4" aria-hidden="true" />}
            title="还没有接入扫描节点"
            description="点击右上角「生成接入密钥」，然后在目标主机或容器中启动 nemesis-node 完成接入。"
          />
        ) : null}
        {runners.length > 0 ? (
          <section aria-label="节点列表" className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
              <span>
                在线 <span className="font-mono font-semibold text-ink">{onlineCount}</span> / 共{' '}
                <span className="font-mono font-semibold text-ink">{runners.length}</span> 个节点
              </span>
              <span className="text-[13px] text-ink-subtle">仅离线节点可以移除</span>
            </div>
            <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
              {runners.map((runner) => (
                <RunnerCard
                  key={runner.id}
                  runner={runner}
                  canManage={canManage && (runner.workspace_id !== null || isSystemAdmin)}
                  onEdit={() => setEditTarget(runner)}
                  onRequestRemove={() => {
                    setDeleteError(null)
                    setDeleteTarget(runner)
                  }}
                />
              ))}
            </ul>
          </section>
        ) : null}
      </div>

      <SlideDrawer
        open={drawerOpen}
        title="生成节点接入密钥"
        description="生成一次性接入密钥，供扫描节点首次认证并换取双向 TLS 证书；密钥明文只显示一次。"
        onClose={closeDrawer}
        footer={
          token ? (
            <>
              <Button
                variant="ghost"
                onClick={() => {
                  setToken(null)
                  setCopied(false)
                  setDrawerError(null)
                }}
              >
                再生成一个
              </Button>
              <Button variant="primary" onClick={closeDrawer}>
                完成
              </Button>
            </>
          ) : (
            <>
              <Button onClick={closeDrawer}>取消</Button>
              <Button
                variant="primary"
                type="submit"
                form="runner-token-form"
                loading={pending}
                icon={<KeyRound className="size-3.5" aria-hidden="true" />}
              >
                生成接入密钥
              </Button>
            </>
          )
        }
      >
        {token ? (
          <div className="flex flex-col gap-4">
            <div className="rounded-lg border border-ok/40 bg-ok/10 p-4">
              <p className="text-xs font-medium text-ok">接入密钥已生成（仅显示一次）</p>
              <div className="mt-2 flex items-start gap-2">
                <code className="min-w-0 flex-1 rounded-md border border-line bg-canvas px-2 py-1.5 font-mono text-[13px] break-all text-ink">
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
              <p className="mt-2 font-mono text-[13px] text-ink-muted">
                过期时间：{formatDateTime(token.expires_at)}
              </p>
            </div>
            <div>
              <p className="text-xs text-ink-muted">在节点主机上执行以下命令完成接入：</p>
              <pre className="mt-1.5 overflow-x-auto rounded-md border border-line bg-canvas p-3 font-mono text-[13px] leading-relaxed text-ink-muted">
                {cliCommand}
              </pre>
              <p className="mt-1.5 text-[13px] text-ink-subtle">
                请妥善保管密钥，关闭抽屉后将无法再次查看完整明文。
              </p>
            </div>
          </div>
        ) : (
          <form id="runner-token-form" onSubmit={onCreateToken} className="flex flex-col gap-4" noValidate>
            <Field label="有效期（分钟）" htmlFor="runner-token-ttl" hint="1–1440 分钟，默认 30 分钟">
              <Input
                id="runner-token-ttl"
                type="number"
                min={1}
                max={1440}
                value={ttl}
                onChange={(event) => setTtl(event.target.value)}
              />
            </Field>
            <div className="flex flex-col gap-1.5">
              <span className="text-xs font-medium text-ink-muted">预设节点标签</span>
              <p className="text-[13px] text-ink-subtle">
                节点接入后会自动带上这些标签，可用于新建任务时按条件匹配扫描节点。
              </p>
              <KeyValueEditor
                rows={labelRows}
                onChange={setLabelRows}
                keyPlaceholder="标签名，如 pool"
                valuePlaceholder="标签值，如 default"
                addLabel="添加标签"
                emptyText="未设置预设标签，节点将不带默认标签。"
              />
            </div>
            {drawerError ? <Notice tone="danger">{drawerError}</Notice> : null}
          </form>
        )}
      </SlideDrawer>
      <RunnerEditDrawer
        open={Boolean(editTarget)}
        workspaceId={workspaceId ?? ''}
        runner={editTarget}
        onClose={() => setEditTarget(null)}
      />
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="移除扫描节点"
        description={
          <>
            确定移除离线扫描节点「
            <span className="font-medium text-ink">{deleteTarget?.name}</span>
            」吗？移除后该节点需使用新的接入密钥重新注册才能再次接入。
          </>
        }
        confirmLabel="确认移除"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void onRemoveRunner()}
        onClose={() => {
          if (!deleting) {
            setDeleteTarget(null)
            setDeleteError(null)
          }
        }}
      />
    </div>
  )
}
