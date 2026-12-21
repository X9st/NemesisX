import { useState } from 'react'
import { Link } from '@tanstack/react-router'
import { useQueryClient } from '@tanstack/react-query'
import {
  Archive,
  ArchiveRestore,
  ArrowLeft,
  CirclePause,
  CirclePlay,
  Download,
  Info,
  MessageSquareText,
  Network,
  RotateCcw,
  Square,
} from 'lucide-react'

import { controlEngagement, downloadEngagementArchive } from '@/api/engagements'
import type { EngagementOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { TokenUsage } from '@/components/ui/TokenUsage'
import { cn } from '@/components/ui/cn'
import { ModeBadge } from '@/features/workbench/components/ModeBadge'
import { isBudgetExhausted } from '@/features/workbench/workbenchUtils'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'
import type { EngagementStatus } from '@/lib/enums'
import { formatRelativeTime } from '@/lib/format'
import { terminalReasonLabel } from '@/lib/labels'
import type { ConnectionState } from '@/stores/eventStore'
import { toast } from '@/stores/toastStore'

import type { WorkbenchViewMode } from '@/stores/layoutStore'

export type { WorkbenchViewMode }

const CONNECTION_META: Record<ConnectionState, { label: string; dot: string }> = {
  idle: { label: '未连接', dot: 'bg-slate-300' },
  connecting: { label: '连接中', dot: 'bg-amber-500' },
  live: { label: '实时同步', dot: 'bg-emerald-500' },
  reconnecting: { label: '重连中', dot: 'bg-amber-500' },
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
  onOpenDetails?: () => void
  onUpdated: () => void
}

interface MainAction {
  action: 'start' | 'pause' | 'resume'
  label: string
  variant: 'dark' | 'secondary'
  icon: typeof CirclePlay
  tokenBudget?: number
  pendingKey: string
}

export function WorkbenchHeader({
  engagement,
  status,
  viewMode,
  onViewModeChange,
  connection,
  outcome,
  onOpenFindings,
  onOpenTraffic,
  onOpenDetails,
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
  const budgetExhausted = isBudgetExhausted(engagement.terminal_reason)

  const runAction = async (
    action: 'start' | 'pause' | 'resume' | 'cancel' | 'archive' | 'unarchive',
    options?: { tokenBudget?: number; pendingKey?: string },
  ): Promise<void> => {
    setPendingAction(options?.pendingKey ?? action)
    try {
      if (options?.tokenBudget !== undefined) {
        await controlEngagement(engagement.id, action, { tokenBudget: options.tokenBudget })
      } else {
        await controlEngagement(engagement.id, action)
      }
      await queryClient.invalidateQueries({ queryKey: ['engagement', engagement.id] })
      onUpdated()
      if (options?.tokenBudget === 0) {
        toast.success('已解除 Token 预算限制，任务继续执行')
      } else if (action === 'start') {
        toast.success('任务已启动')
      } else if (action === 'pause') {
        toast.success('任务已暂停')
      } else if (action === 'resume') {
        toast.success(
          status === 'FAILED' || status === 'CANCELLED'
            ? '任务已从断点继续执行'
            : '任务已继续执行',
        )
      } else if (action === 'archive') {
        toast.success('任务已归档')
      } else if (action === 'unarchive') {
        toast.success('任务已取消归档')
      }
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
  const isArchived = status === 'ARCHIVED'
  const archiveBlocked = ['QUEUED', 'RUNNING', 'PAUSED', 'DEGRADED'].includes(status)
  const mainAction: MainAction | null =
    status === 'DRAFT'
      ? {
          action: 'start',
          label: '启动任务',
          variant: 'dark',
          icon: CirclePlay,
          pendingKey: 'start',
        }
      : status === 'PAUSED'
        ? {
            action: 'resume',
            label: '继续执行',
            variant: 'dark',
            icon: CirclePlay,
            pendingKey: 'resume',
          }
        : status === 'FAILED' || status === 'CANCELLED'
          ? {
              action: 'resume',
              label: '重试 / 继续',
              variant: 'dark',
              icon: RotateCcw,
              pendingKey: 'resume',
            }
          : status === 'COMPLETED' && budgetExhausted
            ? {
                action: 'resume',
                label: '解除限制并继续',
                variant: 'dark',
                icon: RotateCcw,
                tokenBudget: 0,
                pendingKey: 'resume-unlimited',
              }
            : ['RUNNING', 'QUEUED', 'DEGRADED'].includes(status)
              ? {
                  action: 'pause',
                  label: '暂停任务',
                  variant: 'secondary',
                  icon: CirclePause,
                  pendingKey: 'pause',
                }
              : null
  const MainIcon = mainAction?.icon
  const titleTooltip = `${engagement.name} · 任务 ID ${engagement.id} · 更新于 ${formatRelativeTime(engagement.updated_at)}`

  return (
    <header className="flex h-12 shrink-0 items-center gap-1.5 px-3">
      <Link
        to="/engagements"
        aria-label="返回任务列表"
        className="flex size-8 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors duration-150 hover:bg-slate-200/60 hover:text-slate-900"
      >
        <ArrowLeft className="size-[18px]" aria-hidden="true" />
      </Link>

      <h1
        className="min-w-0 max-w-48 shrink truncate text-[13px] leading-tight font-semibold tracking-tight text-slate-900"
        title={titleTooltip}
      >
        {engagement.name}
      </h1>

      {onOpenDetails ? (
        <button
          type="button"
          aria-label="查看任务详情与配置"
          title="任务详情与配置"
          onClick={onOpenDetails}
          className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors duration-150 hover:bg-slate-200/60 hover:text-slate-700"
        >
          <Info className="size-3.5" aria-hidden="true" />
        </button>
      ) : null}

      <span
        className="shrink-0"
        title={
          engagement.terminal_reason
            ? `结束原因：${terminalReasonLabel(engagement.terminal_reason)}`
            : undefined
        }
      >
        <StatusPill status={status} />
      </span>

      <div
        className="ml-1 flex shrink-0 items-center gap-0.5 rounded-lg bg-slate-200/50 p-0.5"
        role="group"
        aria-label="主视图切换"
      >
        <button
          type="button"
          aria-pressed={viewMode === 'conversation'}
          onClick={() => onViewModeChange('conversation')}
          className={cn(
            'inline-flex h-6 items-center gap-1 rounded-md px-2 text-[12px] transition-colors duration-150',
            viewMode === 'conversation'
              ? 'bg-white text-slate-900 shadow-sm'
              : 'text-slate-600 hover:text-slate-900',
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
            'inline-flex h-6 items-center gap-1 rounded-md px-2 text-[12px] transition-colors duration-150',
            viewMode === 'graph'
              ? 'bg-white text-slate-900 shadow-sm'
              : 'text-slate-600 hover:text-slate-900',
          )}
        >
          <Network className="size-3.5" aria-hidden="true" />
          拓扑画布
        </button>
      </div>

      <div className="ml-auto flex min-w-0 shrink-0 items-center gap-2.5">
        <div
          className="flex items-center gap-2 text-[12px] whitespace-nowrap text-slate-600"
          role="group"
          aria-label="任务战果"
        >
          <span title="当前任务关联资产数量">
            资产{' '}
            <span className="font-medium text-slate-900 tabular-nums">{outcome.assets}</span>
          </span>
          <button
            type="button"
            onClick={onOpenFindings}
            title="查看已发现漏洞"
            className="inline-flex items-center gap-1 rounded transition-colors duration-150 hover:text-slate-900"
          >
            {outcome.dangerFindings ? (
              <span
                className="size-1.5 rounded-full bg-red-500"
                title="存在高危或严重漏洞"
                aria-label="存在高危或严重漏洞"
              />
            ) : null}
            漏洞{' '}
            <span className="font-medium text-slate-900 tabular-nums">{outcome.findings}</span>
          </button>
          <button
            type="button"
            onClick={onOpenTraffic}
            title="查看实时流量"
            className="inline-flex items-center gap-1 rounded transition-colors duration-150 hover:text-slate-900"
          >
            流量{' '}
            <span className="font-medium text-slate-900 tabular-nums">{outcome.traffic}</span>
          </button>
          <TokenUsage usage={engagement.token_usage} className="text-[12px]" />
        </div>

        <span
          role="status"
          aria-live="polite"
          title={`实时事件 · ${conn.label}`}
          aria-label={`实时事件 · ${conn.label}`}
          className={cn(
            'inline-flex size-2 shrink-0 items-center justify-center rounded-full',
            conn.dot,
            connection === 'live' && 'animate-pulse',
          )}
        />

        <ModeBadge
          engagementId={engagement.id}
          mode={engagement.operation_mode}
          canSwitch={can('engagement:switch_active_mode')}
          onChanged={() => {
            void queryClient.invalidateQueries({ queryKey: ['engagement', engagement.id] })
            onUpdated()
          }}
        />

        {canRun && (isArchived || !archiveBlocked) ? (
          <button
            type="button"
            aria-label={isArchived ? '取消归档任务' : '归档任务'}
            title={
              isArchived
                ? '取消归档，恢复到归档前的状态'
                : '归档任务，可在任务列表的「已归档」中查看'
            }
            disabled={pendingAction !== null}
            onClick={() => void runAction(isArchived ? 'unarchive' : 'archive')}
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors duration-150 hover:bg-slate-200/60 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {isArchived ? (
              <ArchiveRestore className="size-3.5" aria-hidden="true" />
            ) : (
              <Archive className="size-3.5" aria-hidden="true" />
            )}
          </button>
        ) : null}

        {canExport ? (
          <button
            type="button"
            aria-label="导出任务包"
            title="导出 .nmx 任务包"
            disabled={exporting}
            onClick={() => void onExport()}
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors duration-150 hover:bg-slate-200/60 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Download className="size-3.5" aria-hidden="true" />
          </button>
        ) : null}

        {!isTerminal ? (
          <button
            type="button"
            aria-label="终止任务"
            title={permissionHint ?? '终止任务'}
            disabled={!canRun || pendingAction === 'cancel'}
            onClick={() => void runAction('cancel')}
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors duration-150 hover:bg-slate-200/60 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Square className="size-3" aria-hidden="true" />
          </button>
        ) : null}

        {mainAction && MainIcon ? (
          <Button
            variant={mainAction.variant}
            size="sm"
            loading={pendingAction === mainAction.pendingKey}
            disabled={!canRun}
            title={permissionHint ?? mainAction.label}
            icon={<MainIcon className="size-3.5" aria-hidden="true" />}
            onClick={() =>
              void runAction(mainAction.action, {
                tokenBudget: mainAction.tokenBudget,
                pendingKey: mainAction.pendingKey,
              })
            }
          >
            {mainAction.label}
          </Button>
        ) : null}
      </div>
    </header>
  )
}
