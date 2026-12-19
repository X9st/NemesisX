import { useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  CirclePause,
  CirclePlay,
  Download,
  MessageSquareText,
  Network,
  Square,
} from 'lucide-react'

import { controlEngagement, downloadEngagementArchive } from '@/api/engagements'
import type { EngagementOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Field'
import { ShortId } from '@/components/ui/ShortId'
import { StatusPill } from '@/components/ui/StatusPill'
import { cn } from '@/components/ui/cn'
import { ModeBadge } from '@/features/workbench/components/ModeBadge'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'
import type { EngagementStatus } from '@/lib/enums'
import { formatRelativeTime, summarizeTokens } from '@/lib/format'
import {
  branchLabel,
  operationModeLabel,
  terminalReasonLabel,
} from '@/lib/labels'
import type { ConnectionState } from '@/stores/eventStore'
import { toast } from '@/stores/toastStore'

import type { WorkbenchViewMode } from '@/stores/layoutStore'

export type { WorkbenchViewMode }

const CONNECTION_META: Record<ConnectionState, { label: string; dot: string; text: string }> = {
  idle: { label: '未连接', dot: 'bg-ink-subtle', text: 'text-ink-subtle' },
  connecting: { label: '连接中', dot: 'bg-warn', text: 'text-warn' },
  live: { label: '实时同步', dot: 'bg-ok', text: 'text-ok' },
  reconnecting: { label: '重连中', dot: 'bg-warn', text: 'text-warn' },
}

const TERMINAL_STATUSES: readonly EngagementStatus[] = [
  'COMPLETED',
  'FAILED',
  'CANCELLED',
  'ARCHIVED',
]

interface WorkbenchHeaderProps {
  engagement: EngagementOut
  status: string
  branches: readonly string[]
  branchFilter: string
  onBranchFilterChange: (branch: string) => void
  viewMode: WorkbenchViewMode
  onViewModeChange: (mode: WorkbenchViewMode) => void
  connection: ConnectionState
  outcome: {
    assets: number
    findings: number
    traffic: number
    dangerFindings: boolean
  }
  onOpenFindings: () => void
  onOpenTraffic: () => void
  onUpdated: () => void
}

export function WorkbenchHeader({
  engagement,
  status,
  branches,
  branchFilter,
  onBranchFilterChange,
  viewMode,
  onViewModeChange,
  connection,
  outcome,
  onOpenFindings,
  onOpenTraffic,
  onUpdated,
}: WorkbenchHeaderProps) {
  const { can } = usePermissions()
  const queryClient = useQueryClient()
  const [pendingAction, setPendingAction] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)

  const canRun = can('engagement:create_and_run')
  const canExport = can('evidence:export_raw')
  const isTerminal = (TERMINAL_STATUSES as readonly string[]).includes(status)
  const conn = CONNECTION_META[connection]

  const runAction = async (action: 'start' | 'pause' | 'resume' | 'cancel'): Promise<void> => {
    setPendingAction(action)
    try {
      await controlEngagement(engagement.id, action)
      await queryClient.invalidateQueries({ queryKey: ['engagement', engagement.id] })
      onUpdated()
    } catch (err) {
      toast.error(errorMessage(err, '任务控制操作失败'))
    } finally {
      setPendingAction(null)
    }
  }

  const onExport = async (): Promise<void> => {
    setExporting(true)
    try {
      await downloadEngagementArchive(engagement.id, `${engagement.name || engagement.id}.nmx`)
      toast.success('任务包导出已开始下载')
    } catch (err) {
      toast.error(errorMessage(err, '导出任务包失败'))
    } finally {
      setExporting(false)
    }
  }

  const permissionHint = canRun ? undefined : '需要任务执行权限'

  return (
    <header className="shrink-0 border-b border-line bg-panel">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2.5">
        <Link
          to="/engagements"
          aria-label="返回任务列表"
          className="flex size-9 shrink-0 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
        >
          <ArrowLeft className="size-[18px]" aria-hidden="true" />
        </Link>

        <div className="min-w-0">
          <h1 className="max-w-80 truncate text-base leading-tight font-semibold tracking-tight text-ink">
            {engagement.name}
          </h1>
          <p className="hidden text-[13px] text-ink-muted md:block">
            安全护栏模式：{operationModeLabel(engagement.operation_mode)} · 所有出站请求都会经过安全护栏校验与记录
          </p>
          <p className="flex flex-wrap items-center gap-x-1.5 font-mono text-[12px] text-ink-subtle">
            <ShortId id={engagement.id} label="任务 ID" />
            <span>· 更新于 {formatRelativeTime(engagement.updated_at)} · Token{' '}
            {summarizeTokens(engagement.token_usage)}</span>
          </p>
        </div>

        <StatusPill status={status} />
        <ModeBadge
          engagementId={engagement.id}
          mode={engagement.operation_mode}
          canSwitch={can('engagement:switch_active_mode')}
          onChanged={() => {
            void queryClient.invalidateQueries({ queryKey: ['engagement', engagement.id] })
            onUpdated()
          }}
        />

        <div
          className="flex items-center gap-1.5"
          role="group"
          aria-label="任务战果"
        >
          <span
            className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-canvas px-2 text-[13px] text-ink-muted"
            title="当前任务关联资产数量"
          >
            资产 <span className="font-mono text-ink tabular-nums">{outcome.assets}</span>
          </span>
          <button
            type="button"
            onClick={onOpenFindings}
            title="查看已发现漏洞"
            className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-canvas px-2 text-[13px] text-ink-muted transition-colors duration-150 hover:border-line-strong hover:text-ink"
          >
            {outcome.dangerFindings ? (
              <span
                className="size-1.5 rounded-full bg-danger"
                title="存在高危或严重漏洞"
                aria-label="存在高危或严重漏洞"
              />
            ) : null}
            漏洞 <span className="font-mono text-ink tabular-nums">{outcome.findings}</span>
          </button>
          <button
            type="button"
            onClick={onOpenTraffic}
            title="查看实时流量"
            className="inline-flex h-7 items-center gap-1 rounded-md border border-line bg-canvas px-2 text-[13px] text-ink-muted transition-colors duration-150 hover:border-line-strong hover:text-ink"
          >
            流量 <span className="font-mono text-ink tabular-nums">{outcome.traffic}</span>
          </button>
        </div>

        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          {status === 'DRAFT' ? (
            <Button
              variant="primary"
              size="sm"
              loading={pendingAction === 'start'}
              disabled={!canRun}
              title={permissionHint}
              icon={<CirclePlay className="size-3.5" aria-hidden="true" />}
              onClick={() => void runAction('start')}
            >
              开始
            </Button>
          ) : null}
          {status === 'PAUSED' ? (
            <Button
              variant="primary"
              size="sm"
              loading={pendingAction === 'resume'}
              disabled={!canRun}
              title={permissionHint}
              icon={<CirclePlay className="size-3.5" aria-hidden="true" />}
              onClick={() => void runAction('resume')}
            >
              继续
            </Button>
          ) : null}
          {status === 'RUNNING' || status === 'QUEUED' ? (
            <Button
              size="sm"
              loading={pendingAction === 'pause'}
              disabled={!canRun}
              title={permissionHint}
              icon={<CirclePause className="size-3.5" aria-hidden="true" />}
              onClick={() => void runAction('pause')}
            >
              暂停
            </Button>
          ) : null}
          {!isTerminal ? (
            <Button
              variant="danger"
              size="sm"
              loading={pendingAction === 'cancel'}
              disabled={!canRun}
              title={permissionHint}
              icon={<Square className="size-3" aria-hidden="true" />}
              onClick={() => void runAction('cancel')}
            >
              终止
            </Button>
          ) : null}
          {canExport ? (
            <Button
              size="sm"
              loading={exporting}
              icon={<Download className="size-3.5" aria-hidden="true" />}
              onClick={() => void onExport()}
              title="导出 .nmx 任务包"
            >
              导出任务包
            </Button>
          ) : null}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-2">
        <div className="flex shrink-0 items-center gap-2 whitespace-nowrap">
          <span className="whitespace-nowrap text-xs font-medium text-ink-muted">探索路径</span>
          <Select
            aria-label="按探索路径过滤"
            value={branchFilter}
            onChange={(event) => onBranchFilterChange(event.target.value)}
            className="w-40!"
          >
            <option value="all">全部路径</option>
            {branches.map((branch) => (
              <option key={branch} value={branch}>
                {branchLabel(branch)}
              </option>
            ))}
          </Select>
        </div>

        <div className="flex items-center gap-1 rounded-md border border-line bg-canvas p-1" role="group" aria-label="主视图切换">
          <button
            type="button"
            aria-pressed={viewMode === 'conversation'}
            onClick={() => onViewModeChange('conversation')}
            className={cn(
              'inline-flex h-8 items-center gap-1.5 rounded px-2.5 text-[13px] transition-colors duration-150',
              viewMode === 'conversation'
                ? 'bg-accent-soft text-accent'
                : 'text-ink-muted hover:text-ink',
            )}
          >
            <MessageSquareText className="size-3.5" aria-hidden="true" />
            对话流
          </button>
          <button
            type="button"
            aria-pressed={viewMode === 'graph'}
            onClick={() => onViewModeChange('graph')}
            className={cn(
              'inline-flex h-8 items-center gap-1.5 rounded px-2.5 text-[13px] transition-colors duration-150',
              viewMode === 'graph' ? 'bg-accent-soft text-accent' : 'text-ink-muted hover:text-ink',
            )}
          >
            <Network className="size-3.5" aria-hidden="true" />
            拓扑画布
          </button>
        </div>

        {engagement.terminal_reason ? (
          <Badge tone="warn" title="结束原因">
            {terminalReasonLabel(engagement.terminal_reason)}
          </Badge>
        ) : null}

        <span
          className={cn(
            'ml-auto inline-flex items-center gap-1.5 rounded-md border border-line bg-canvas px-2.5 py-1 text-[13px]',
            conn.text,
          )}
          role="status"
          aria-live="polite"
        >
          <span className={cn('size-1.5 rounded-full', conn.dot)} aria-hidden="true" />
          实时事件 · {conn.label}
        </span>
      </div>
    </header>
  )
}
