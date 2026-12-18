import { useEffect, useState } from 'react'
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

type InspectorTab = 'thought' | 'traffic' | 'source'

interface InspectorPanelProps {
  engagement: EngagementOut
  checkpoint: CheckpointOut | null
  onFork: (checkpoint: CheckpointOut) => void
}

export function InspectorPanel({ engagement, checkpoint, onFork }: InspectorPanelProps) {
  const { can } = usePermissions()
  const [active, setActive] = useState<InspectorTab>('thought')

  useEffect(() => {
    setActive('thought')
  }, [checkpoint?.id])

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
          <p className="text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">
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
        active={active}
        onChange={(id) => setActive(id as InspectorTab)}
        className="shrink-0 bg-panel"
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {active === 'thought' ? (
          checkpoint ? (
            <ThoughtChainTab checkpoint={checkpoint} />
          ) : (
            <div className="p-3">
              <EmptyState
                icon={<MessageSquare className="size-4" aria-hidden="true" />}
                title="点击节点查看思考链"
                description="在画布或时间线上选择任意节点，这里会展示推理摘要、当前目标与状态快照。"
              />
            </div>
          )
        ) : null}

        {active === 'traffic' ? (
          <TrafficReplayTab
            engagementId={engagement.id}
            checkpoint={checkpoint}
            canReplay={can('engagement:create_and_run')}
          />
        ) : null}

        {active === 'source' ? (
          <SourceCodeTab checkpoint={checkpoint} sourceCodeRef={engagement.source_code_ref} />
        ) : null}
      </div>
    </div>
  )
}
