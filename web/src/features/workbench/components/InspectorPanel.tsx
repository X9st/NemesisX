import { GitFork, MessageSquare, Network, Terminal } from 'lucide-react'

import type { CheckpointOut, EngagementOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { ShortId } from '@/components/ui/ShortId'
import { Tabs, type TabItem } from '@/components/ui/Tabs'
import { SourceCodeTab } from '@/features/workbench/components/SourceCodeTab'
import { ThoughtChainTab } from '@/features/workbench/components/ThoughtChainTab'
import { TrafficReplayTab } from '@/features/workbench/components/TrafficReplayTab'
import { describeCheckpoint } from '@/features/workbench/graph/buildGraph'
import { usePermissions } from '@/hooks/usePermissions'

export type InspectorTab = 'thought' | 'traffic' | 'source'

interface InspectorPanelProps {
  engagement: EngagementOut
  checkpoint: CheckpointOut | null
  activeTab: InspectorTab
  onTabChange: (tab: InspectorTab) => void
  onFork: (checkpoint: CheckpointOut) => void
}

export function InspectorPanel({
  engagement,
  checkpoint,
  activeTab,
  onTabChange,
  onFork,
}: InspectorPanelProps) {
  const { can } = usePermissions()

  const tabs: TabItem[] = [
    {
      id: 'thought',
      label: '思考链',
      icon: <MessageSquare className="size-3" aria-hidden="true" />,
    },
    {
      id: 'traffic',
      label: 'HTTP 流量',
      icon: <Network className="size-3" aria-hidden="true" />,
    },
    {
      id: 'source',
      label: '源代码',
      icon: <Terminal className="size-3" aria-hidden="true" />,
    },
  ]

  return (
    <div className="flex h-full min-w-0 flex-col bg-panel">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line px-3 py-2">
        <div className="min-w-0">
          <p className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">
            节点详情
          </p>
          <p className="mt-0.5 truncate text-xs text-ink">
            {checkpoint ? (
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <span className="truncate">{describeCheckpoint(checkpoint).label}</span>
                <span>·</span>
                <ShortId id={checkpoint.id} label="节点 ID" />
              </span>
            ) : (
              '未选择节点'
            )}
          </p>
        </div>
        {checkpoint ? (
          <Button
            size="sm"
            variant="secondary"
            disabled={!can('engagement:fork_branch')}
            title={
              can('engagement:fork_branch')
                ? '从此步新建分支（探索路径）'
                : '需要分支探索权限'
            }
            icon={<GitFork className="size-3" aria-hidden="true" />}
            onClick={() => onFork(checkpoint)}
          >
            从此步新建分支
          </Button>
        ) : null}
      </div>

      <Tabs
        tabs={tabs}
        active={activeTab}
        onChange={(id) => onTabChange(id as InspectorTab)}
        className="shrink-0 bg-panel"
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {activeTab === 'thought' ? (
          checkpoint ? (
            <ThoughtChainTab checkpoint={checkpoint} />
          ) : (
            <div className="p-3">
              <EmptyState
                icon={<MessageSquare className="size-4" aria-hidden="true" />}
                title="点击节点查看思考链"
                description="在对话流、拓扑画布或大纲中选择任意节点，这里会展示推理摘要、证据与状态快照。"
              />
            </div>
          )
        ) : null}

        {activeTab === 'traffic' ? (
          <TrafficReplayTab
            engagementId={engagement.id}
            checkpoint={checkpoint}
            canReplay={can('engagement:create_and_run')}
          />
        ) : null}

        {activeTab === 'source' ? (
          <SourceCodeTab checkpoint={checkpoint} sourceCodeRef={engagement.source_code_ref} />
        ) : null}
      </div>
    </div>
  )
}
