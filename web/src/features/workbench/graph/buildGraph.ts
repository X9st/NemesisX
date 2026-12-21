import type { Edge, Node } from '@xyflow/react'

import type { CheckpointOut, ExplorationBranchOut } from '@/api/types'
import {
  describeCheckpoint,
  type NodeKind,
  type NodeTone,
} from '@/features/workbench/graph/describe'
import {
  checkpointRole,
  type CheckpointRole,
} from '@/features/workbench/roleStyles'
import type { CheckpointNodeType } from '@/lib/enums'

export {
  describeCheckpoint,
  nodeKindFor,
  nodeTypeLabel,
  type GraphNodePresentation,
  type NodeKind,
  type NodeTone,
} from '@/features/workbench/graph/describe'

export const TOPOLOGY_COLUMN_SPACING = 300
export const TOPOLOGY_ROW_SPACING = 140
export const TOPOLOGY_ROOT_Y = 0
export const TOPOLOGY_BRANCH_Y = 180
export const TOPOLOGY_CONTENT_Y = 360
export const TOOL_GROUP_MIN_RUN = 3

export interface GraphNodeData extends Record<string, unknown> {
  checkpointId: string
  kind: NodeKind
  nodeType: CheckpointNodeType
  branchName: string
  label: string
  subtitle: string
  badge: string | null
  tone: NodeTone
  createdAt: string
  toolName: string | null
  statusCode: number | null
  blocked: boolean
  severity: string | null
  role: CheckpointRole
  groupId?: string
  groupCount?: number
  groupChildren?: string[]
  expanded?: boolean
  branchSource?: string
  onToggleGroup?: (groupId: string) => void
}

export type FlowNode = Node<GraphNodeData, NodeKind>

export interface BuildGraphOptions {
  branches?: readonly ExplorationBranchOut[]
  expandedGroups?: ReadonlySet<string>
}

function actionNode(checkpoint: CheckpointOut, position: { x: number; y: number }): FlowNode {
  const presentation = describeCheckpoint(checkpoint)
  return {
    id: checkpoint.id,
    type: presentation.kind,
    position,
    data: {
      checkpointId: checkpoint.id,
      kind: presentation.kind,
      nodeType: checkpoint.node_type,
      branchName: checkpoint.branch_name,
      label: presentation.label,
      subtitle: presentation.subtitle,
      badge: presentation.badge,
      tone: presentation.tone,
      createdAt: checkpoint.created_at,
      toolName: presentation.toolName,
      statusCode: presentation.statusCode,
      blocked: presentation.blocked,
      severity: presentation.severity,
      role: checkpointRole(checkpoint),
    },
  }
}

interface BranchGroup {
  id: string
  checkpoints: CheckpointOut[]
}

type BranchItem =
  | { kind: 'node'; checkpoint: CheckpointOut }
  | { kind: 'group'; group: BranchGroup }

function buildBranchItems(
  content: readonly CheckpointOut[],
  branchName: string,
): BranchItem[] {
  const items: BranchItem[] = []
  let index = 0
  while (index < content.length) {
    const current = content[index]
    if (current && current.node_type === 'TOOL_CALL') {
      let end = index
      while (end < content.length && content[end]?.node_type === 'TOOL_CALL') {
        end += 1
      }
      const run = content.slice(index, end)
      if (run.length >= TOOL_GROUP_MIN_RUN && run[0]) {
        items.push({
          kind: 'group',
          group: { id: `group:${branchName}:${run[0].id}`, checkpoints: run },
        })
        index = end
        continue
      }
    }
    if (current) {
      items.push({ kind: 'node', checkpoint: current })
    }
    index += 1
  }
  return items
}

function branchSourceLabel(
  branchName: string,
  meta: ExplorationBranchOut | undefined,
  items: readonly CheckpointOut[],
): string {
  if (meta?.source === 'AUTO') {
    return '自动规划'
  }
  if (meta?.source === 'HUMAN') {
    return '人工指令'
  }
  if (branchName === 'main') {
    return '主路径'
  }
  if (
    items.some(
      (item) =>
        item.payload.auto_branch === true ||
        typeof item.payload.branch_source === 'string',
    )
  ) {
    return '自动规划'
  }
  if (
    items.some(
      (item) =>
        item.node_type === 'HUMAN_INTERVENTION' ||
        typeof item.payload.instruction_override === 'string',
    ) ||
    branchName.startsWith('cmd-')
  ) {
    return '人工指令'
  }
  return '历史分支'
}

function branchTitleFor(
  branchName: string,
  meta: ExplorationBranchOut | undefined,
  items: readonly CheckpointOut[],
): string {
  if (meta?.title?.trim()) {
    return meta.title.trim()
  }
  for (const item of items) {
    const title = item.payload.branch_title
    if (typeof title === 'string' && title.trim()) {
      return title.trim()
    }
    const instruction = item.payload.instruction_override
    if (typeof instruction === 'string' && instruction.trim()) {
      const firstLine = instruction.trim().split('\n')[0]?.trim() ?? ''
      if (firstLine) {
        return firstLine.length > 44 ? `${firstLine.slice(0, 43)}…` : firstLine
      }
    }
  }
  return branchName === 'main' ? '主探索路径' : branchName
}

/**
 * Build a top-to-bottom tree:
 *   root goal → exploration branch anchors → branch-local node chains.
 * Consecutive tool calls (>= 3) collapse into a tool-group node per branch.
 */
export function buildGraph(
  checkpoints: readonly CheckpointOut[],
  options: BuildGraphOptions = {},
): {
  nodes: FlowNode[]
  edges: Edge[]
} {
  if (checkpoints.length === 0) {
    return { nodes: [], edges: [] }
  }
  const branchesMeta = options.branches ?? []
  const expandedGroups = options.expandedGroups ?? new Set<string>()
  const sorted = [...checkpoints].sort((a, b) => {
    const byTime = a.created_at.localeCompare(b.created_at)
    return byTime !== 0 ? byTime : a.id.localeCompare(b.id)
  })
  const rootCheckpoint =
    sorted.find((item) => item.parent_id === null && item.branch_name === 'main') ??
    sorted.find((item) => item.parent_id === null) ??
    sorted[0]
  if (!rootCheckpoint) {
    return { nodes: [], edges: [] }
  }

  const metaMap = new Map(branchesMeta.map((item) => [item.branch_name, item]))
  const grouped = new Map<string, CheckpointOut[]>()
  for (const checkpoint of sorted) {
    const list = grouped.get(checkpoint.branch_name) ?? []
    list.push(checkpoint)
    grouped.set(checkpoint.branch_name, list)
  }
  const orderedNames: string[] = ['main']
  const sortedMeta = [...branchesMeta].sort((a, b) => {
    const byPriority = (a.priority ?? 100) - (b.priority ?? 100)
    if (byPriority !== 0) {
      return byPriority
    }
    return a.created_at.localeCompare(b.created_at)
  })
  for (const meta of sortedMeta) {
    if (!orderedNames.includes(meta.branch_name)) {
      orderedNames.push(meta.branch_name)
    }
  }
  for (const name of grouped.keys()) {
    if (!orderedNames.includes(name)) {
      orderedNames.push(name)
    }
  }
  const branchCount = orderedNames.length
  const nodes: FlowNode[] = []
  const edges: Edge[] = []
  const rootData = describeCheckpoint(rootCheckpoint)
  nodes.push({
    id: rootCheckpoint.id,
    type: rootData.kind,
    position: { x: 0, y: TOPOLOGY_ROOT_Y },
    data: {
      checkpointId: rootCheckpoint.id,
      kind: rootData.kind,
      nodeType: rootCheckpoint.node_type,
      branchName: rootCheckpoint.branch_name,
      label: rootData.label,
      subtitle: rootData.subtitle,
      badge: rootData.badge,
      tone: rootData.tone,
      createdAt: rootCheckpoint.created_at,
      toolName: rootData.toolName,
      statusCode: rootData.statusCode,
      blocked: rootData.blocked,
      severity: rootData.severity,
      role: checkpointRole(rootCheckpoint),
    },
  })
  const rootNodeId = rootCheckpoint.id

  orderedNames.forEach((branchName, columnIndex) => {
    const branchCheckpoints = grouped.get(branchName) ?? []
    const meta = metaMap.get(branchName)
    const columnX = (columnIndex - (branchCount - 1) / 2) * TOPOLOGY_COLUMN_SPACING
    const branchTitle = branchTitleFor(branchName, meta, branchCheckpoints)
    const sourceLabel = branchSourceLabel(branchName, meta, branchCheckpoints)

    const anchorCandidate = branchCheckpoints[0]
    const consumesAnchor =
      branchName !== 'main' &&
      anchorCandidate !== undefined &&
      (anchorCandidate.payload.auto_branch === true ||
        anchorCandidate.payload.root === true ||
        anchorCandidate.node_type === 'HUMAN_INTERVENTION')
    const anchorCheckpointId =
      branchName === 'main'
        ? rootNodeId
        : consumesAnchor && anchorCandidate
          ? anchorCandidate.id
          : (anchorCandidate?.id ?? rootNodeId)
    const anchorCreatedAt =
      branchName === 'main'
        ? rootCheckpoint.created_at
        : (anchorCandidate?.created_at ?? rootCheckpoint.created_at)
    const branchNodeId = `branch:${branchName}`
    const content = branchCheckpoints.filter((checkpoint) => {
      if (branchName === 'main' && checkpoint.id === rootNodeId) {
        return false
      }
      if (consumesAnchor && anchorCandidate && checkpoint.id === anchorCandidate.id) {
        return false
      }
      return true
    })

    nodes.push({
      id: branchNodeId,
      type: 'branch',
      position: { x: columnX, y: TOPOLOGY_BRANCH_Y },
      data: {
        checkpointId: anchorCheckpointId,
        kind: 'branch',
        nodeType: 'PLAN',
        branchName,
        label: branchTitle,
        subtitle:
          meta?.objective?.trim() ||
          `${sourceLabel} · ${content.length} 个执行节点`,
        badge: sourceLabel,
        tone: 'accent',
        createdAt: anchorCreatedAt,
        toolName: null,
        statusCode: null,
        blocked: false,
        severity: null,
        role: 'planner',
        branchSource: sourceLabel,
      },
    })
    edges.push({
      id: `${rootNodeId}->${branchNodeId}`,
      source: rootNodeId,
      target: branchNodeId,
      animated: branchName !== 'main',
      style: {
        stroke: branchName !== 'main' ? 'var(--accent)' : 'var(--line-strong)',
        strokeWidth: 1.5,
      },
    })

    const items = buildBranchItems(content, branchName)
    const sequence: string[] = []
    let slot = 0
    for (const item of items) {
      const y = TOPOLOGY_CONTENT_Y + slot * TOPOLOGY_ROW_SPACING
      if (item.kind === 'node') {
        const node = actionNode(item.checkpoint, { x: columnX, y })
        nodes.push(node)
        sequence.push(node.id)
        slot += 1
        continue
      }
      const group = item.group
      const expanded = expandedGroups.has(group.id)
      const first = group.checkpoints[0]
      const last = group.checkpoints[group.checkpoints.length - 1]
      const toolNames = Array.from(
        new Set(
          group.checkpoints
            .map((checkpoint) =>
              typeof checkpoint.payload.tool === 'string'
                ? checkpoint.payload.tool
                : '工具调用',
            )
            .filter(Boolean),
        ),
      )
      const groupRole = first ? checkpointRole(first) : 'executor'
      const groupNodeId = group.id
      const groupPresentation = first ? describeCheckpoint(first) : null
      nodes.push({
        id: groupNodeId,
        type: 'toolGroup',
        position: { x: columnX, y },
        data: {
          checkpointId: (last ?? first)?.id ?? rootNodeId,
          kind: 'toolGroup',
          nodeType: 'TOOL_CALL',
          branchName,
          label: `工具调用 × ${group.checkpoints.length}`,
          subtitle: `${toolNames.slice(0, 3).join(' / ')}${toolNames.length > 3 ? ' …' : ''}`,
          badge: expanded ? '收起' : `${group.checkpoints.length} 个`,
          tone: groupRole === 'verifier' ? 'warn' : (groupPresentation?.tone ?? 'ok'),
          createdAt: (first ?? rootCheckpoint).created_at,
          toolName: toolNames.join(', '),
          statusCode: null,
          blocked: false,
          severity: null,
          role: groupRole,
          groupId: group.id,
          groupCount: group.checkpoints.length,
          groupChildren: group.checkpoints.map((checkpoint) => checkpoint.id),
          expanded,
        },
      })
      sequence.push(groupNodeId)
      slot += 1
      if (expanded) {
        for (const checkpoint of group.checkpoints) {
          const childY = TOPOLOGY_CONTENT_Y + slot * TOPOLOGY_ROW_SPACING
          const child = actionNode(checkpoint, { x: columnX, y: childY })
          nodes.push(child)
          sequence.push(child.id)
          slot += 1
        }
      }
    }

    sequence.forEach((nodeId, index) => {
      const sourceId = index === 0 ? branchNodeId : sequence[index - 1]
      if (!sourceId) {
        return
      }
      edges.push({
        id: `${sourceId}->${nodeId}`,
        source: sourceId,
        target: nodeId,
        animated: branchName !== 'main',
        style: {
          stroke: branchName !== 'main' ? 'var(--accent)' : 'var(--line-strong)',
          strokeWidth: 1.5,
        },
      })
    })
  })

  return { nodes, edges }
}
