import { useMemo } from 'react'
import {
  Background,
  Controls,
  ReactFlow,
  type NodeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'

import type { CheckpointOut } from '@/api/types'
import { CompactionNode } from '@/features/workbench/components/nodes/CompactionNode'
import { FindingNode } from '@/features/workbench/components/nodes/FindingNode'
import { PlanNode } from '@/features/workbench/components/nodes/PlanNode'
import { ToolCallNode } from '@/features/workbench/components/nodes/ToolCallNode'
import { buildGraph } from '@/features/workbench/graph/buildGraph'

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
}

export function AttackGraph({ checkpoints, selectedId, onSelect }: AttackGraphProps) {
  const { nodes, edges } = useMemo(() => buildGraph(checkpoints), [checkpoints])
  const decoratedNodes = useMemo(
    () => nodes.map((node) => ({ ...node, selected: node.id === selectedId })),
    [nodes, selectedId],
  )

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
        onNodeClick={(_event, node) => onSelect(node.id)}
        aria-label="攻击路径拓扑画布"
      >
        <Background gap={24} size={1} color="var(--line)" />
        <Controls showInteractive={false} position="bottom-right" />
      </ReactFlow>
      {checkpoints.length === 0 ? (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <p className="rounded-md border border-dashed border-line-strong bg-panel px-4 py-3 text-xs text-ink-subtle">
            暂无检查点。启动战役后，AI 的每一步推理与工具调用会实时出现在画布上。
          </p>
        </div>
      ) : null}
    </div>
  )
}
