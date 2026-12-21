import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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

import type { CheckpointOut, ExplorationBranchOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { BranchNode } from '@/features/workbench/components/nodes/BranchNode'
import { CompactionNode } from '@/features/workbench/components/nodes/CompactionNode'
import { FindingNode } from '@/features/workbench/components/nodes/FindingNode'
import { PlanNode } from '@/features/workbench/components/nodes/PlanNode'
import { ToolCallNode } from '@/features/workbench/components/nodes/ToolCallNode'
import { ToolGroupNode } from '@/features/workbench/components/nodes/ToolGroupNode'
import { buildGraph, type FlowNode } from '@/features/workbench/graph/buildGraph'

export const DEFAULT_TOPOLOGY_ZOOM = 0.9
export const MIN_TOPOLOGY_ZOOM = 0.35
export const MAX_TOPOLOGY_ZOOM = 1.8

const nodeTypes = {
  branch: BranchNode,
  plan: PlanNode,
  tool: ToolCallNode,
  toolGroup: ToolGroupNode,
  finding: FindingNode,
  compaction: CompactionNode,
} as unknown as NodeTypes

interface TopologyCanvasProps {
  checkpoints: readonly CheckpointOut[]
  branches?: readonly ExplorationBranchOut[]
  selectedId: string | null
  onSelect: (checkpointId: string) => void
  focusBranch?: string | null
  canStart?: boolean
  starting?: boolean
  startLabel?: string
  onStart?: () => void
  focusRequest?: { nodeId: string; seq: number } | null
}

export function TopologyCanvas({
  checkpoints,
  branches = [],
  selectedId,
  onSelect,
  focusBranch = null,
  canStart = false,
  starting = false,
  startLabel = '立即启动任务',
  onStart,
  focusRequest = null,
}: TopologyCanvasProps) {
  const flowRef = useRef<ReactFlowInstance<FlowNode & { selected: boolean }, Edge> | null>(
    null,
  )
  const [expandedGroups, setExpandedGroups] = useState<ReadonlySet<string>>(new Set())
  const toggleGroup = useCallback((groupId: string) => {
    setExpandedGroups((current) => {
      const next = new Set(current)
      if (next.has(groupId)) {
        next.delete(groupId)
      } else {
        next.add(groupId)
      }
      return next
    })
  }, [])
  const { nodes, edges } = useMemo(
    () => buildGraph(checkpoints, { branches, expandedGroups }),
    [checkpoints, branches, expandedGroups],
  )
  const decoratedNodes = useMemo(
    () =>
      nodes.map((node) => ({
        ...node,
        selected: node.id === selectedId || node.data.checkpointId === selectedId,
        data:
          node.type === 'toolGroup'
            ? { ...node.data, expanded: expandedGroups.has(node.id), onToggleGroup: toggleGroup }
            : node.data,
      })),
    [nodes, selectedId, expandedGroups, toggleGroup],
  )
  const rootNodeId = useMemo(() => {
    const childIds = new Set(edges.map((edge) => edge.target))
    return nodes.find((node) => !childIds.has(node.id))?.id ?? nodes[0]?.id ?? null
  }, [nodes, edges])

  const centerOn = useCallback(
    (nodeId: string | null, zoom: number, duration = 0) => {
      if (!nodeId) {
        return
      }
      const node = nodes.find(
        (item) => item.id === nodeId || item.data.checkpointId === nodeId,
      )
      if (!node) {
        return
      }
      void flowRef.current?.setCenter(node.position.x + 112, node.position.y + 40, {
        zoom,
        duration,
      })
    },
    [nodes],
  )

  const initialFocusId = focusBranch
    ? `branch:${focusBranch}`
    : rootNodeId

  useEffect(() => {
    if (!flowRef.current || !focusBranch) {
      return
    }
    centerOn(`branch:${focusBranch}`, DEFAULT_TOPOLOGY_ZOOM, 250)
  }, [focusBranch, centerOn])

  useEffect(() => {
    if (!focusRequest || !flowRef.current) {
      return
    }
    centerOn(focusRequest.nodeId, 1, 300)
  }, [focusRequest, centerOn])

  return (
    <div className="relative h-full w-full">
      <ReactFlow
        nodes={decoratedNodes}
        edges={edges}
        nodeTypes={nodeTypes}
        defaultViewport={{ x: 0, y: 0, zoom: DEFAULT_TOPOLOGY_ZOOM }}
        minZoom={MIN_TOPOLOGY_ZOOM}
        maxZoom={MAX_TOPOLOGY_ZOOM}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        defaultEdgeOptions={{ type: 'smoothstep' }}
        proOptions={{ hideAttribution: true }}
        onInit={(instance) => {
          flowRef.current = instance
          centerOn(initialFocusId, DEFAULT_TOPOLOGY_ZOOM, 0)
        }}
        onNodeClick={(_event, node) => onSelect(node.data.checkpointId)}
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
