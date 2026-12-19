import { useEffect, useMemo, useRef } from 'react'
import { CirclePlay } from 'lucide-react'
import {
  Background,
  Controls,
  ReactFlow,
  type Edge,
  type NodeTypes,
  type ReactFlowInstance,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'

import type { CheckpointOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { CompactionNode } from '@/features/workbench/components/nodes/CompactionNode'
import { FindingNode } from '@/features/workbench/components/nodes/FindingNode'
import { PlanNode } from '@/features/workbench/components/nodes/PlanNode'
import { ToolCallNode } from '@/features/workbench/components/nodes/ToolCallNode'
import { buildGraph, type FlowNode } from '@/features/workbench/graph/buildGraph'

const nodeTypes = {
  plan: PlanNode,
  tool: ToolCallNode,
  finding: FindingNode,
  compaction: CompactionNode,
} as unknown as NodeTypes

interface AttackGraphProps {
  checkpoints: readonly CheckpointOut[]
  selectedId: string | null
  onSelect: (checkpointId: string) => void
  canStart?: boolean
  starting?: boolean
  startLabel?: string
  onStart?: () => void
  focusRequest?: { nodeId: string; seq: number } | null
}

export function AttackGraph({
  checkpoints,
  selectedId,
  onSelect,
  canStart = false,
  starting = false,
  startLabel = '立即启动任务',
  onStart,
  focusRequest = null,
}: AttackGraphProps) {
  const flowRef = useRef<ReactFlowInstance<FlowNode & { selected: boolean }, Edge> | null>(null)
  const { nodes, edges } = useMemo(() => buildGraph(checkpoints), [checkpoints])
  const decoratedNodes = useMemo(
    () => nodes.map((node) => ({ ...node, selected: node.id === selectedId })),
    [nodes, selectedId],
  )

  useEffect(() => {
    if (!focusRequest) {
      return
    }
    void flowRef.current?.fitView({
      nodes: [{ id: focusRequest.nodeId }],
      padding: 0.4,
      duration: 300,
      maxZoom: 1.2,
    })
  }, [focusRequest])

  return (
    <div className="relative h-full w-full">
      <ReactFlow
        nodes={decoratedNodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
        minZoom={0.15}
        maxZoom={1.8}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        defaultEdgeOptions={{ type: 'smoothstep' }}
        proOptions={{ hideAttribution: true }}
        onInit={(instance) => {
          flowRef.current = instance
        }}
        onNodeClick={(_event, node) => onSelect(node.id)}
        aria-label="攻击路径拓扑画布"
      >
        <Background gap={24} size={1} color="var(--line)" />
        <Controls showInteractive={false} position="bottom-right" />
      </ReactFlow>
      {checkpoints.length === 0 ? (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-4">
          <div className="pointer-events-auto flex max-w-sm flex-col items-center gap-3 rounded-lg border border-dashed border-line-strong bg-panel px-5 py-4 text-center">
            <p className="text-xs leading-relaxed text-ink-subtle">
              暂无检查点。启动任务后，AI 的每一步推理与工具调用会实时出现在画布上。
            </p>
            {canStart && onStart ? (
              <Button
                variant="primary"
                size="sm"
                loading={starting}
                icon={<CirclePlay className="size-3.5" aria-hidden="true" />}
                onClick={onStart}
              >
                {startLabel}
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  )
}
