import { useEffect, useMemo, useState } from 'react'
import { useParams } from '@tanstack/react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { queryAssets } from '@/api/assets'
import {
  controlEngagement,
  getEngagement,
  listCheckpoints,
  listExplorationBranches,
  skipExplorationBranch,
  submitIntervention,
} from '@/api/engagements'
import { listFindings } from '@/api/findings'
import { listLlmEndpoints } from '@/api/settings'
import type { CheckpointOut, FindingOut } from '@/api/types'
import { CenteredSpinner } from '@/components/ui/Spinner'
import {
  CommandInputBar,
  type CommandMentionOption,
} from '@/features/workbench/components/CommandInputBar'
import { ConversationStream } from '@/features/workbench/components/ConversationStream'
import { EngagementDetailsDrawer } from '@/features/workbench/components/EngagementDetailsDrawer'
import { ForkModal } from '@/features/workbench/components/ForkModal'
import { InspectorPanel, type InspectorTab } from '@/features/workbench/components/InspectorPanel'
import { OutlineSidebar } from '@/features/workbench/components/OutlineSidebar'
import { PlannerStream } from '@/features/workbench/components/PlannerStream'
import { WorkbenchError } from '@/features/workbench/components/WorkbenchError'
import { TopologyCanvas } from '@/features/workbench/components/TopologyCanvas'
import { WorkbenchHeader } from '@/features/workbench/components/WorkbenchHeader'
import { useEventStream } from '@/features/workbench/hooks/useEventStream'
import { EditEngagementDrawer } from '@/features/engagements/EditEngagementDrawer'
import {
  activeBranchFor,
  hasSevereFinding,
  isBudgetExhausted,
  pickFindingCheckpoint,
  taskAssetIds,
} from '@/features/workbench/workbenchUtils'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'
import { severityLabel } from '@/lib/findingStatus'
import { assetTypeLabel } from '@/lib/labels'
import { useEventStore } from '@/stores/eventStore'
import { useLayoutStore } from '@/stores/layoutStore'
import { toast } from '@/stores/toastStore'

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
  const branchesQuery = useQuery({
    queryKey: ['exploration-branches', engagementId],
    queryFn: () => listExplorationBranches(engagementId),
    enabled: Boolean(engagementId),
    retry: false,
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
  const llmEndpointsQuery = useQuery({
    queryKey: ['llm-endpoints', workspaceIdForQueries],
    queryFn: () => listLlmEndpoints(workspaceIdForQueries),
    enabled: Boolean(workspaceIdForQueries),
    staleTime: 60_000,
    retry: false,
  })

  const connection = useEventStream(engagementId || undefined)
  const liveCheckpoints = useEventStore((state) => state.checkpoints)
  const liveFindingsCount = useEventStore((state) => state.findings.length)
  const traffic = useEventStore((state) => state.traffic)
  const statusEvent = useEventStore((state) => state.statusEvent)

  const viewMode = useLayoutStore((state) => state.workbenchViewMode)
  const setViewMode = useLayoutStore((state) => state.setWorkbenchViewMode)
  const outlineCollapsed = useLayoutStore((state) => state.outlineCollapsed)
  const setOutlineCollapsed = useLayoutStore((state) => state.setOutlineCollapsed)

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null)
  const [inspectorOpen, setInspectorOpen] = useState(false)
  const [branchFilter, setBranchFilter] = useState('all')
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('thought')
  const [forkTarget, setForkTarget] = useState<CheckpointOut | null>(null)
  const [starting, setStarting] = useState(false)
  const [outlineScrollToken, setOutlineScrollToken] = useState(0)
  const [graphFocus, setGraphFocus] = useState<{ nodeId: string; seq: number } | null>(null)
  const [submittingCommand, setSubmittingCommand] = useState(false)
  const [pendingInstruction, setPendingInstruction] = useState<string | null>(null)
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [editOpen, setEditOpen] = useState(false)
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
  const selectedFinding = useMemo(
    () => findings.find((item) => item.id === selectedFindingId) ?? null,
    [findings, selectedFindingId],
  )
  const branchMeta = useMemo(() => branchesQuery.data ?? [], [branchesQuery.data])
  const isPlannerView = branchFilter === 'planner'
  const visibleCheckpoints = useMemo(
    () =>
      branchFilter === 'all' || isPlannerView
        ? checkpoints
        : checkpoints.filter((item) => item.branch_name === branchFilter),
    [branchFilter, isPlannerView, checkpoints],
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
  const modelLabel = useMemo(() => {
    const names = Array.from(
      new Set(
        (llmEndpointsQuery.data ?? [])
          .map((item) => item.model_name?.trim() ?? '')
          .filter((name) => name.length > 0),
      ),
    )
    if (names.length === 0) {
      return '未配置模型'
    }
    if (names.length <= 2) {
      return names.join(' / ')
    }
    return `${names.slice(0, 2).join(' / ')} +${names.length - 2}`
  }, [llmEndpointsQuery.data])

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
      void queryClient.invalidateQueries({ queryKey: ['exploration-branches', engagementId] })
    }
  }, [liveStatus, engagementId, queryClient, workspaceIdForQueries])

  useEffect(() => {
    if (engagementId) {
      void queryClient.invalidateQueries({ queryKey: ['exploration-branches', engagementId] })
    }
  }, [checkpoints.length, engagementId, queryClient])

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
  const canRun = can('engagement:create_and_run')
  const budgetExhausted = isBudgetExhausted(terminalReason)
  const liftBudget = status === 'COMPLETED' && budgetExhausted
  const canQuickStart =
    canRun &&
    (['DRAFT', 'PAUSED', 'FAILED', 'CANCELLED', 'QUEUED'].includes(status) || liftBudget)
  // Completed tasks can be woken up by a new human instruction; only archived tasks are locked.
  const canSendCommand = status !== 'ARCHIVED'

  const onQuickStart = async (): Promise<void> => {
    setStarting(true)
    try {
      const resuming = ['PAUSED', 'FAILED', 'CANCELLED'].includes(status) || liftBudget
      const action = resuming ? 'resume' : 'start'
      if (liftBudget) {
        await controlEngagement(engagement.id, action, { tokenBudget: 0 })
      } else {
        await controlEngagement(engagement.id, action)
      }
      await queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
      await queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
      toast.success(
        liftBudget
          ? '已解除 Token 预算限制，任务继续执行'
          : status === 'FAILED' || status === 'CANCELLED'
            ? '任务已从断点继续执行'
            : action === 'resume'
              ? '任务已继续执行'
              : '任务已启动',
      )
    } catch (err) {
      toast.error(errorMessage(err, '启动任务失败'))
    } finally {
      setStarting(false)
    }
  }

  const selectCheckpoint = (checkpointId: string): void => {
    setSelectedFindingId(null)
    setSelectedId(checkpointId)
    setInspectorTab('thought')
    setInspectorOpen(true)
  }

  const inspectCheckpoint = (
    checkpoint: CheckpointOut,
    tab: 'traffic' | 'source',
  ): void => {
    setSelectedFindingId(null)
    setSelectedId(checkpoint.id)
    setInspectorTab(tab)
    setInspectorOpen(true)
  }

  const onBranchSelect = (targetBranch: string): void => {
    setBranchFilter((current) => (current === targetBranch ? 'all' : targetBranch))
  }

  const onPlannerSelect = (): void => {
    setBranchFilter((current) => (current === 'planner' ? 'all' : 'planner'))
  }

  const onBranchSkip = async (branchName: string): Promise<void> => {
    try {
      await skipExplorationBranch(engagementId, branchName)
      await queryClient.invalidateQueries({ queryKey: ['exploration-branches', engagementId] })
      toast.success('已跳过该探索方向')
    } catch (err) {
      toast.error(errorMessage(err, '跳过分支失败'))
    }
  }

  const onFindingSelect = (finding: FindingOut): void => {
    const target = pickFindingCheckpoint(finding, checkpoints)
    if (target) {
      setSelectedId(target.id)
      setBranchFilter('all')
      setGraphFocus((current) => ({ nodeId: target.id, seq: (current?.seq ?? 0) + 1 }))
    }
    setSelectedFindingId(finding.id)
    setInspectorTab('report')
    setInspectorOpen(true)
  }

  const onOpenFindingCheckpoint = (checkpoint: CheckpointOut): void => {
    const findingId =
      typeof checkpoint.payload.finding_id === 'string' ? checkpoint.payload.finding_id : null
    const match =
      findings.find((item) => item.id === findingId) ??
      findings.find((item) => item.checkpoint_node_id === checkpoint.id)
    if (match) {
      onFindingSelect(match)
      return
    }
    selectCheckpoint(checkpoint.id)
  }

  const onOpenFindings = (): void => {
    setOutlineCollapsed(false)
    setOutlineScrollToken((value) => value + 1)
  }

  const onOpenTraffic = (): void => {
    const target = selected ?? checkpoints[checkpoints.length - 1] ?? null
    if (!target) {
      toast.info('暂无可查看流量的检查点')
      return
    }
    setSelectedFindingId(null)
    setSelectedId(target.id)
    setInspectorTab('traffic')
    setInspectorOpen(true)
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
      setSelectedFindingId(null)
      setSelectedId(checkpoint.id)
      setBranchFilter('all')
      setInspectorTab('thought')
      setPendingInstruction(null)
      await queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
      await queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
      await queryClient.invalidateQueries({
        queryKey: ['engagements', engagement.workspace_id],
      })
      await queryClient.invalidateQueries({ queryKey: ['exploration-branches', engagementId] })
      toast.success(
        status === 'DRAFT'
          ? '已携带指令启动任务'
          : status === 'FAILED' || status === 'CANCELLED'
            ? '已携带新指令重试任务'
            : status === 'COMPLETED'
              ? '指令已提交，任务已唤醒继续执行'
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

  const usage = engagement.token_usage ?? null
  const promptTokens =
    typeof usage?.prompt_tokens === 'number' && Number.isFinite(usage.prompt_tokens)
      ? usage.prompt_tokens
      : 0
  const cachedTokens =
    typeof usage?.cached_tokens === 'number' && Number.isFinite(usage.cached_tokens)
      ? usage.cached_tokens
      : 0
  const completionTokens =
    typeof usage?.completion_tokens === 'number' && Number.isFinite(usage.completion_tokens)
      ? usage.completion_tokens
      : 0

  return (
    <div className="workbench-light flex h-full min-h-0 flex-col overflow-hidden bg-[#F8F9FA] text-slate-900">
      <WorkbenchHeader
        engagement={engagement}
        status={status}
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
        onOpenDetails={() => setDetailsOpen(true)}
        onUpdated={() => {
          void queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
          void queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
          void queryClient.invalidateQueries({
            queryKey: ['exploration-branches', engagementId],
          })
        }}
      />

        <div className="relative flex min-h-0 flex-1 gap-3 overflow-hidden p-3">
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
            branchMeta={branchMeta}
            plannerSelected={isPlannerView}
            onPlannerSelect={onPlannerSelect}
            onBranchSkip={canRun ? (name) => void onBranchSkip(name) : undefined}
            promptTokens={promptTokens}
            cachedTokens={cachedTokens}
            completionTokens={completionTokens}
          />
          <section
            data-testid="workbench-main"
            className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-sm"
          >
            <div className="min-h-0 flex-1">
              {viewMode === 'graph' ? (
                <TopologyCanvas
                  checkpoints={checkpoints}
                  branches={branchMeta}
                  selectedId={selectedId}
                  onSelect={selectCheckpoint}
                  focusBranch={
                    branchFilter !== 'all' && branchFilter !== 'planner' ? branchFilter : null
                  }
                  canStart={canQuickStart}
                  starting={starting}
                  startLabel={
                    liftBudget
                      ? '解除限制并继续'
                      : status === 'PAUSED'
                        ? '继续任务'
                        : status === 'FAILED' || status === 'CANCELLED'
                          ? '重试任务'
                          : '立即启动任务'
                  }
                  onStart={() => void onQuickStart()}
                  focusRequest={graphFocus}
                />
              ) : isPlannerView ? (
                <PlannerStream
                  checkpoints={checkpoints}
                  branches={branchMeta}
                  onSelectBranch={setBranchFilter}
                  onSelectCheckpoint={selectCheckpoint}
                />
              ) : (
                <ConversationStream
                  checkpoints={visibleCheckpoints}
                  selectedId={selectedId}
                  traffic={traffic}
                  pendingInstruction={pendingInstruction}
                  sessionName={engagement.name}
                  branchName={activeBranch}
                  modelLabel={modelLabel}
                  tokenUsage={engagement.token_usage}
                  onSelectCheckpoint={selectCheckpoint}
                  onOpenFinding={onOpenFindingCheckpoint}
                  onInspect={inspectCheckpoint}
                />
              )}
            </div>
            {canRun ? (
              <CommandInputBar
                status={status}
                mentions={mentions}
                submitting={submittingCommand}
                disabled={!canSendCommand}
                disabledReason="任务已归档，无法发送指挥指令"
                onSubmit={onSubmitCommand}
              />
            ) : null}
          </section>
          {inspectorOpen ? (
            <aside
              data-testid="inspector-drawer"
              aria-label="节点详情面板"
              className="flex w-[380px] max-w-[44vw] shrink-0 flex-col overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-sm motion-safe:animate-[drawer-slide-in_200ms_ease-out] xl:w-[420px]"
            >
              <InspectorPanel
                engagement={engagement}
                checkpoint={selected}
                finding={selectedFinding}
                activeTab={inspectorTab}
                onTabChange={setInspectorTab}
                onFork={(checkpoint) => setForkTarget(checkpoint)}
                onClose={() => setInspectorOpen(false)}
              />
            </aside>
          ) : null}
        </div>

      <EngagementDetailsDrawer
        open={detailsOpen}
        engagement={engagement}
        onClose={() => setDetailsOpen(false)}
        onEdit={
          canRun
            ? () => {
                setDetailsOpen(false)
                setEditOpen(true)
              }
            : undefined
        }
      />

      <EditEngagementDrawer
        open={editOpen}
        workspaceId={engagement.workspace_id}
        engagement={engagement}
        surfaceClassName="workbench-light"
        onClose={() => setEditOpen(false)}
        onSaved={(updated) => {
          queryClient.setQueryData(['engagement', engagementId], updated)
          void queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
          void queryClient.invalidateQueries({
            queryKey: ['engagements', engagement.workspace_id],
          })
          void queryClient.invalidateQueries({
            queryKey: ['exploration-branches', engagementId],
          })
        }}
      />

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
