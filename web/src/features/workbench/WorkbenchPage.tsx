import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Allotment } from 'allotment'
import 'allotment/dist/style.css'
import { ArrowLeft } from 'lucide-react'

import { queryAssets } from '@/api/assets'
import {
  controlEngagement,
  getEngagement,
  listCheckpoints,
  submitIntervention,
} from '@/api/engagements'
import { listFindings } from '@/api/findings'
import type { CheckpointOut, FindingOut } from '@/api/types'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { AttackGraph } from '@/features/workbench/components/AttackGraph'
import { BottomDrawer, type DrawerTab } from '@/features/workbench/components/BottomDrawer'
import { BreakerBanner } from '@/features/workbench/components/BreakerBanner'
import {
  CommandInputBar,
  type CommandMentionOption,
} from '@/features/workbench/components/CommandInputBar'
import { ConversationStream } from '@/features/workbench/components/ConversationStream'
import { ForkModal } from '@/features/workbench/components/ForkModal'
import { InspectorPanel, type InspectorTab } from '@/features/workbench/components/InspectorPanel'
import { OutlineSidebar } from '@/features/workbench/components/OutlineSidebar'
import { WorkbenchHeader } from '@/features/workbench/components/WorkbenchHeader'
import { useEventStream } from '@/features/workbench/hooks/useEventStream'
import {
  activeBranchFor,
  hasSevereFinding,
  pickFindingCheckpoint,
  taskAssetIds,
} from '@/features/workbench/workbenchUtils'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage, isForbidden, isNotFound } from '@/lib/errors'
import { severityLabel } from '@/lib/findingStatus'
import { assetTypeLabel, branchLabel } from '@/lib/labels'
import { useEventStore } from '@/stores/eventStore'
import { useLayoutStore } from '@/stores/layoutStore'
import { toast } from '@/stores/toastStore'

const TERMINAL_STATUSES: ReadonlySet<string> = new Set([
  'COMPLETED',
  'FAILED',
  'CANCELLED',
  'ARCHIVED',
])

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

  const engagement = engagementQuery.data ?? null
  const workspaceIdForQueries = engagement?.workspace_id ?? ''

  const checkpointsQuery = useQuery({
    queryKey: ['checkpoints', engagementId],
    queryFn: () => listCheckpoints(engagementId),
    enabled: Boolean(engagementId),
  })
  const findingsQuery = useQuery({
    queryKey: ['workbench-findings', workspaceIdForQueries, engagementId],
    queryFn: () => listFindings(workspaceIdForQueries, { engagement_id: engagementId }),
    enabled: Boolean(workspaceIdForQueries && engagementId),
  })
  const assetsQuery = useQuery({
    queryKey: ['workbench-assets', workspaceIdForQueries],
    queryFn: () =>
      queryAssets(workspaceIdForQueries, { query: 'risk >= 0', limit: 100, offset: 0 }),
    enabled: Boolean(workspaceIdForQueries),
    staleTime: 30_000,
  })

  const connection = useEventStream(engagementId || undefined)
  const liveCheckpoints = useEventStore((state) => state.checkpoints)
  const liveFindingsCount = useEventStore((state) => state.findings.length)
  const traffic = useEventStore((state) => state.traffic)
  const terminal = useEventStore((state) => state.terminal)
  const statusEvent = useEventStore((state) => state.statusEvent)
  const clearTerminal = useEventStore((state) => state.clearTerminal)

  const viewMode = useLayoutStore((state) => state.workbenchViewMode)
  const setViewMode = useLayoutStore((state) => state.setWorkbenchViewMode)
  const outlineCollapsed = useLayoutStore((state) => state.outlineCollapsed)
  const setOutlineCollapsed = useLayoutStore((state) => state.setOutlineCollapsed)

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [branchFilter, setBranchFilter] = useState('all')
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('thought')
  const [drawerTab, setDrawerTab] = useState<DrawerTab>('traffic')
  const [drawerCollapsed, setDrawerCollapsed] = useState(true)
  const [forkTarget, setForkTarget] = useState<CheckpointOut | null>(null)
  const [starting, setStarting] = useState(false)
  const [outlineScrollToken, setOutlineScrollToken] = useState(0)
  const [graphFocus, setGraphFocus] = useState<{ nodeId: string; seq: number } | null>(null)
  const [submittingCommand, setSubmittingCommand] = useState(false)
  const [pendingInstruction, setPendingInstruction] = useState<string | null>(null)
  const { can } = usePermissions()

  useEffect(() => {
    if (liveFindingsCount > 0 && workspaceIdForQueries) {
      void queryClient.invalidateQueries({
        queryKey: ['workbench-findings', workspaceIdForQueries, engagementId],
      })
    }
  }, [liveFindingsCount, workspaceIdForQueries, engagementId, queryClient])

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

  const findings = useMemo<FindingOut[]>(() => findingsQuery.data ?? [], [findingsQuery.data])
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
  const activeBranch = useMemo(
    () => activeBranchFor(checkpoints, branchFilter),
    [checkpoints, branchFilter],
  )
  const assetIds = useMemo(() => taskAssetIds(checkpoints, findings), [checkpoints, findings])
  const taskAssets = useMemo(() => {
    const lookup = new Set(assetIds)
    return (assetsQuery.data?.items ?? []).filter((asset) => lookup.has(asset.id))
  }, [assetsQuery.data, assetIds])
  const mentions = useMemo<CommandMentionOption[]>(
    () => [
      ...taskAssets.map((asset) => ({
        id: `asset:${asset.id}`,
        kind: 'asset' as const,
        label: asset.identifier,
        hint: assetTypeLabel(asset.asset_type),
      })),
      ...findings.map((finding) => ({
        id: `finding:${finding.id}`,
        kind: 'finding' as const,
        label: finding.title,
        hint: severityLabel(finding.severity),
      })),
    ],
    [taskAssets, findings],
  )

  const liveStatus = statusEvent?.status ?? null
  useEffect(() => {
    if (liveStatus) {
      void queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
      void queryClient.invalidateQueries({
        queryKey: ['workbench-findings', workspaceIdForQueries, engagementId],
      })
    }
  }, [liveStatus, engagementId, queryClient, workspaceIdForQueries])

  useEffect(() => {
    if (!selectedId && checkpoints.length > 0) {
      setSelectedId(checkpoints[checkpoints.length - 1].id)
    }
  }, [checkpoints, selectedId])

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
  const isTerminal = TERMINAL_STATUSES.has(status)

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

  const selectCheckpoint = (checkpointId: string): void => {
    setSelectedId(checkpointId)
    setInspectorTab('thought')
  }

  const inspectCheckpoint = (
    checkpoint: CheckpointOut,
    tab: 'traffic' | 'source',
  ): void => {
    setSelectedId(checkpoint.id)
    setInspectorTab(tab)
  }

  const onBranchSelect = (targetBranch: string): void => {
    setBranchFilter((current) => (current === targetBranch ? 'all' : targetBranch))
  }

  const onFindingSelect = (finding: FindingOut): void => {
    const target = pickFindingCheckpoint(finding, checkpoints)
    if (!target) {
      toast.error('未找到该漏洞对应的检查点节点')
      return
    }
    setSelectedId(target.id)
    setBranchFilter('all')
    setInspectorTab('traffic')
    setGraphFocus((current) => ({ nodeId: target.id, seq: (current?.seq ?? 0) + 1 }))
  }

  const onOpenFindings = (): void => {
    setOutlineCollapsed(false)
    setOutlineScrollToken((value) => value + 1)
  }

  const onOpenTraffic = (): void => {
    setDrawerTab('traffic')
    setDrawerCollapsed(false)
  }

  const onSubmitCommand = async (instruction: string): Promise<boolean> => {
    setSubmittingCommand(true)
    setPendingInstruction(instruction)
    try {
      const checkpoint = await submitIntervention(engagementId, {
        instruction,
        ...(status === 'DRAFT' ? {} : { branch_name: activeBranch }),
      })
      queryClient.setQueryData<CheckpointOut[]>(['checkpoints', engagementId], (current) => {
        const list = current ?? []
        return list.some((item) => item.id === checkpoint.id)
          ? list
          : [...list, checkpoint]
      })
      setSelectedId(checkpoint.id)
      setBranchFilter('all')
      setInspectorTab('thought')
      setPendingInstruction(null)
      await queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
      await queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
      await queryClient.invalidateQueries({
        queryKey: ['engagements', engagement.workspace_id],
      })
      toast.success(
        status === 'DRAFT'
          ? '已携带指令启动任务'
          : '指令已提交，任务将继续执行',
      )
      return true
    } catch (err) {
      toast.error(errorMessage(err, '发送指令失败'))
      return false
    } finally {
      setPendingInstruction(null)
      setSubmittingCommand(false)
    }
  }

  const findingCount = findingsQuery.isSuccess
    ? findings.length
    : (engagement.finding_counts?.critical ?? 0) +
      (engagement.finding_counts?.high ?? 0) +
      (engagement.finding_counts?.medium ?? 0) +
      (engagement.finding_counts?.low ?? 0)
  const dangerFindings =
    hasSevereFinding(findings) ||
    (engagement.finding_counts?.critical ?? 0) + (engagement.finding_counts?.high ?? 0) > 0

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
        outcome={{
          assets: assetIds.length,
          findings: findingCount,
          traffic: traffic.length,
          dangerFindings,
        }}
        onOpenFindings={onOpenFindings}
        onOpenTraffic={onOpenTraffic}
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
          <Allotment.Pane preferredSize="56%" minSize={360}>
            <div className="flex h-full min-h-0 min-w-0 flex-col">
              <div className="flex min-h-0 min-w-0 flex-1">
                <OutlineSidebar
                  collapsed={outlineCollapsed}
                  onToggle={() => setOutlineCollapsed(!outlineCollapsed)}
                  checkpoints={checkpoints}
                  status={status}
                  branchFilter={branchFilter}
                  onBranchSelect={onBranchSelect}
                  findings={findings}
                  findingsLoading={findingsQuery.isPending}
                  onFindingSelect={onFindingSelect}
                  scrollToFindingsToken={outlineScrollToken}
                />
                <div className="flex min-h-0 min-w-0 flex-1 flex-col">
                  <div className="min-h-0 flex-1">
                    {viewMode === 'graph' ? (
                      <AttackGraph
                        checkpoints={visibleCheckpoints}
                        selectedId={selectedId}
                        onSelect={selectCheckpoint}
                        canStart={canQuickStart}
                        starting={starting}
                        startLabel={status === 'PAUSED' ? '继续任务' : '立即启动任务'}
                        onStart={() => void onQuickStart()}
                        focusRequest={graphFocus}
                      />
                    ) : (
                      <ConversationStream
                        checkpoints={visibleCheckpoints}
                        selectedId={selectedId}
                        traffic={traffic}
                        pendingInstruction={pendingInstruction}
                        onSelectCheckpoint={selectCheckpoint}
                        onInspect={inspectCheckpoint}
                      />
                    )}
                  </div>
                  {canRun ? (
                    <CommandInputBar
                      status={status}
                      mentions={mentions}
                      submitting={submittingCommand}
                      disabled={isTerminal}
                      disabledReason="任务已结束，无法发送指挥指令"
                      onSubmit={onSubmitCommand}
                    />
                  ) : null}
                </div>
              </div>
              <BottomDrawer
                engagementId={engagementId}
                checkpointId={selectedId}
                traffic={traffic}
                terminal={terminal}
                activeTab={drawerTab}
                collapsed={drawerCollapsed}
                onTabChange={setDrawerTab}
                onCollapsedChange={setDrawerCollapsed}
                onClearTerminal={clearTerminal}
              />
            </div>
          </Allotment.Pane>
          <Allotment.Pane minSize={320}>
            <InspectorPanel
              engagement={engagement}
              checkpoint={selected}
              activeTab={inspectorTab}
              onTabChange={setInspectorTab}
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
