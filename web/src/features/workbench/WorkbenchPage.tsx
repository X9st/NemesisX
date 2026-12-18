import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Allotment } from 'allotment'
import 'allotment/dist/style.css'
import { ArrowLeft } from 'lucide-react'

import { controlEngagement, getEngagement, listCheckpoints } from '@/api/engagements'
import type { CheckpointOut } from '@/api/types'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { AttackGraph } from '@/features/workbench/components/AttackGraph'
import { BottomDrawer } from '@/features/workbench/components/BottomDrawer'
import { BreakerBanner } from '@/features/workbench/components/BreakerBanner'
import { ForkModal } from '@/features/workbench/components/ForkModal'
import { InspectorPanel } from '@/features/workbench/components/InspectorPanel'
import { TimelineView } from '@/features/workbench/components/TimelineView'
import {
  WorkbenchHeader,
  type WorkbenchViewMode,
} from '@/features/workbench/components/WorkbenchHeader'
import { useEventStream } from '@/features/workbench/hooks/useEventStream'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage, isForbidden, isNotFound } from '@/lib/errors'
import { branchLabel } from '@/lib/labels'
import { useEventStore } from '@/stores/eventStore'
import { toast } from '@/stores/toastStore'

function WorkbenchError({ error }: { error: unknown }) {
  const forbidden = isForbidden(error)
  const notFound = isNotFound(error)
  return (
    <div className="flex h-full items-center justify-center p-6">
      <div className="w-full px-6">
        <EmptyState
          title={notFound ? '任务不存在' : forbidden ? '无权访问该任务' : '任务加载失败'}
          description={
            notFound
              ? '该任务可能已被删除，或不属于当前工作空间。'
              : forbidden
                ? '当前工作空间角色没有查看权限。'
                : errorMessage(error, '请确认控制面服务是否已启动')
          }
          action={
            <Link
              to="/engagements"
              className="inline-flex items-center gap-1.5 text-xs text-accent hover:underline"
            >
              <ArrowLeft className="size-3.5" aria-hidden="true" />
              返回任务列表
            </Link>
          }
        />
      </div>
    </div>
  )
}

export function WorkbenchPage() {
  const params = useParams({ strict: false }) as unknown as { eid?: string }
  const engagementId = typeof params.eid === 'string' ? params.eid : ''
  const queryClient = useQueryClient()

  const engagementQuery = useQuery({
    queryKey: ['engagement', engagementId],
    queryFn: () => getEngagement(engagementId),
    enabled: Boolean(engagementId),
  })
  const checkpointsQuery = useQuery({
    queryKey: ['checkpoints', engagementId],
    queryFn: () => listCheckpoints(engagementId),
    enabled: Boolean(engagementId),
  })

  const connection = useEventStream(engagementId || undefined)
  const liveCheckpoints = useEventStore((state) => state.checkpoints)
  const traffic = useEventStore((state) => state.traffic)
  const terminal = useEventStore((state) => state.terminal)
  const statusEvent = useEventStore((state) => state.statusEvent)
  const clearTerminal = useEventStore((state) => state.clearTerminal)

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [viewMode, setViewMode] = useState<WorkbenchViewMode>('graph')
  const [branchFilter, setBranchFilter] = useState('all')
  const [forkTarget, setForkTarget] = useState<CheckpointOut | null>(null)
  const [starting, setStarting] = useState(false)
  const { can } = usePermissions()

  const checkpoints = useMemo<CheckpointOut[]>(() => {
    const merged = new Map<string, CheckpointOut>()
    for (const item of checkpointsQuery.data ?? []) {
      merged.set(item.id, item)
    }
    for (const item of liveCheckpoints) {
      merged.set(item.id, { ...(merged.get(item.id) ?? item), ...item })
    }
    return [...merged.values()].sort((a, b) => a.created_at.localeCompare(b.created_at))
  }, [checkpointsQuery.data, liveCheckpoints])

  const branches = useMemo(
    () => Array.from(new Set(checkpoints.map((item) => item.branch_name))).sort(),
    [checkpoints],
  )
  const visibleCheckpoints = useMemo(
    () =>
      branchFilter === 'all'
        ? checkpoints
        : checkpoints.filter((item) => item.branch_name === branchFilter),
    [branchFilter, checkpoints],
  )
  const selected = useMemo(
    () => checkpoints.find((item) => item.id === selectedId) ?? null,
    [checkpoints, selectedId],
  )

  const liveStatus = statusEvent?.status ?? null
  useEffect(() => {
    if (liveStatus) {
      void queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
    }
  }, [liveStatus, engagementId, queryClient])

  useEffect(() => {
    if (!selectedId && checkpoints.length > 0) {
      setSelectedId(checkpoints[checkpoints.length - 1].id)
    }
  }, [checkpoints, selectedId])

  const engagement = engagementQuery.data ?? null

  if (!engagementId) {
    return <WorkbenchError error={null} />
  }

  if (engagementQuery.isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <CenteredSpinner label="正在加载任务工作台…" />
      </div>
    )
  }

  if (engagementQuery.isError || !engagement) {
    return <WorkbenchError error={engagementQuery.error} />
  }

  const status = statusEvent?.status ?? engagement.status
  const terminalReason = statusEvent?.terminal_reason ?? engagement.terminal_reason
  const branch = statusEvent?.branch ?? null
  const canRun = can('engagement:create_and_run')
  const canQuickStart = canRun && ['DRAFT', 'PAUSED', 'QUEUED'].includes(status)

  const onQuickStart = async (): Promise<void> => {
    setStarting(true)
    try {
      const action = status === 'PAUSED' ? 'resume' : 'start'
      await controlEngagement(engagement.id, action)
      await queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
      await queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
      toast.success(action === 'resume' ? '任务已继续执行' : '任务已启动')
    } catch (err) {
      toast.error(errorMessage(err, '启动任务失败'))
    } finally {
      setStarting(false)
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-canvas">
      <WorkbenchHeader
        engagement={engagement}
        status={status}
        branches={branches}
        branchFilter={branchFilter}
        onBranchFilterChange={setBranchFilter}
        viewMode={viewMode}
        onViewModeChange={setViewMode}
        connection={connection}
        onUpdated={() => {
          void queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
          void queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
        }}
      />

      <BreakerBanner status={status} terminalReason={terminalReason} />

      {branch && branch !== 'main' ? (
        <div className="border-b border-line px-3 py-1">
          <Notice tone="info" className="py-1">
            当前实时事件来自探索路径 <span className="font-mono">{branchLabel(branch)}</span>
          </Notice>
        </div>
      ) : null}

      <div className="min-h-0 flex-1">
        <Allotment>
          <Allotment.Pane preferredSize="54%" minSize={300}>
            <div className="flex h-full min-h-0 min-w-0 flex-col">
              <div className="min-h-0 flex-1">
                {viewMode === 'graph' ? (
                  <AttackGraph
                    checkpoints={visibleCheckpoints}
                    selectedId={selectedId}
                    onSelect={setSelectedId}
                    canStart={canQuickStart}
                    starting={starting}
                    startLabel={status === 'PAUSED' ? '继续任务' : '立即启动任务'}
                    onStart={() => void onQuickStart()}
                  />
                ) : (
                  <TimelineView
                    checkpoints={visibleCheckpoints}
                    selectedId={selectedId}
                    onSelect={setSelectedId}
                  />
                )}
              </div>
              <BottomDrawer
                engagementId={engagementId}
                checkpointId={selectedId}
                traffic={traffic}
                terminal={terminal}
                onClearTerminal={clearTerminal}
              />
            </div>
          </Allotment.Pane>
          <Allotment.Pane minSize={320}>
            <InspectorPanel
              engagement={engagement}
              checkpoint={selected}
              onFork={(checkpoint) => setForkTarget(checkpoint)}
            />
          </Allotment.Pane>
        </Allotment>
      </div>

      <ForkModal
        open={Boolean(forkTarget)}
        engagementId={engagementId}
        checkpoint={forkTarget}
        status={status}
        onClose={() => setForkTarget(null)}
        onForked={(response) => {
          if (response.checkpoint) {
            setSelectedId(response.checkpoint.id)
            setBranchFilter('all')
          }
        }}
      />
    </div>
  )
}
