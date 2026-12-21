import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { BranchNode } from '@/features/workbench/components/nodes/BranchNode'
import { CompactionNode } from '@/features/workbench/components/nodes/CompactionNode'
import { FindingNode } from '@/features/workbench/components/nodes/FindingNode'
import { PlanNode } from '@/features/workbench/components/nodes/PlanNode'
import { ToolCallNode } from '@/features/workbench/components/nodes/ToolCallNode'
import { ToolGroupNode } from '@/features/workbench/components/nodes/ToolGroupNode'
import {
  TOPOLOGY_BRANCH_Y,
  TOPOLOGY_CONTENT_Y,
  TOPOLOGY_ROOT_Y,
  buildGraph,
  describeCheckpoint,
  nodeKindFor,
} from '@/features/workbench/graph/buildGraph'
import { makeCheckpoint } from '@/test/fixtures'

const plan = makeCheckpoint({
  id: 'cp-plan',
  node_type: 'PLAN',
  created_at: '2025-01-01T00:00:01Z',
  state_snapshot: { working_memory_summary: '枚举订单接口', active_goals: ['确认鉴权'] },
  payload: { summary: '规划探索步骤' },
})

const tool = makeCheckpoint({
  id: 'cp-tool',
  parent_id: 'cp-plan',
  node_type: 'TOOL_CALL',
  created_at: '2025-01-01T00:00:02Z',
  payload: {
    tool: 'http_request',
    arguments: { method: 'POST', url: 'https://target.example/api/orders' },
    status_code: 403,
    block_reason: 'READ_ONLY_BLOCKED',
  },
})

const finding = makeCheckpoint({
  id: 'cp-finding',
  parent_id: 'cp-tool',
  node_type: 'FINDING_DISCOVERY',
  branch_name: 'bypass',
  created_at: '2025-01-01T00:00:03Z',
  payload: { title: 'SQL 注入', severity: 'HIGH', vuln_class: 'SQLI' },
})

const compaction = makeCheckpoint({
  id: 'cp-compact',
  parent_id: 'cp-finding',
  node_type: 'COMPACTION',
  created_at: '2025-01-01T00:00:04Z',
  payload: { summary: '压缩历史上下文' },
})

describe('buildGraph 与节点映射', () => {
  it('nodeKindFor 将节点类型映射到 4 类画布节点', () => {
    expect(nodeKindFor('PLAN')).toBe('plan')
    expect(nodeKindFor('HUMAN_INTERVENTION')).toBe('plan')
    expect(nodeKindFor('SAST_HYPOTHESIS')).toBe('plan')
    expect(nodeKindFor('TOOL_CALL')).toBe('tool')
    expect(nodeKindFor('FINDING_DISCOVERY')).toBe('finding')
    expect(nodeKindFor('COMPACTION')).toBe('compaction')
  })

  it('生成根节点 → 探索分支锚点 → 分支内节点的树状布局与连接', () => {
    const { nodes, edges } = buildGraph([compaction, finding, tool, plan])
    const byId = new Map(nodes.map((node) => [node.id, node]))

    const root = byId.get('cp-plan')
    expect(root?.type).toBe('plan')
    expect(root?.position).toEqual({ x: 0, y: TOPOLOGY_ROOT_Y })

    const mainBranch = byId.get('branch:main')
    const bypassBranch = byId.get('branch:bypass')
    expect(mainBranch?.type).toBe('branch')
    expect(bypassBranch?.type).toBe('branch')
    expect(mainBranch?.position.y).toBe(TOPOLOGY_BRANCH_Y)
    expect(bypassBranch?.position.y).toBe(TOPOLOGY_BRANCH_Y)
    expect(mainBranch?.position.x).not.toBe(bypassBranch?.position.x)
    expect(mainBranch?.data.badge).toBe('主路径')
    expect(bypassBranch?.data.badge).toBe('历史分支')

    const toolNode = byId.get('cp-tool')
    const compactionNode = byId.get('cp-compact')
    const findingNode = byId.get('cp-finding')
    expect(toolNode?.type).toBe('tool')
    expect(compactionNode?.type).toBe('compaction')
    expect(findingNode?.type).toBe('finding')
    // Same branch shares a column; depth grows downward (no long horizontal line).
    expect(toolNode?.position.x).toBe(mainBranch?.position.x)
    expect(compactionNode?.position.x).toBe(mainBranch?.position.x)
    expect(findingNode?.position.x).toBe(bypassBranch?.position.x)
    expect(toolNode?.position.y).toBe(TOPOLOGY_CONTENT_Y)
    expect(compactionNode?.position.y).toBeGreaterThan(toolNode?.position.y ?? 0)
    expect((findingNode?.position.y ?? 0) >= TOPOLOGY_CONTENT_Y).toBe(true)

    expect(edges.some((edge) => edge.source === 'cp-plan' && edge.target === 'branch:main')).toBe(true)
    expect(edges.some((edge) => edge.source === 'cp-plan' && edge.target === 'branch:bypass')).toBe(true)
    expect(edges.some((edge) => edge.source === 'branch:main' && edge.target === 'cp-tool')).toBe(true)
    expect(edges.some((edge) => edge.source === 'cp-tool' && edge.target === 'cp-compact')).toBe(true)
    const branchEdge = edges.find((edge) => edge.target === 'cp-finding')
    expect(branchEdge?.animated).toBe(true)
    const mainEdge = edges.find((edge) => edge.source === 'branch:main')
    expect(mainEdge?.animated).toBe(false)
    expect(byId.get('cp-plan')?.data.role).toBe('planner')
    expect(toolNode?.data.role).toBe('executor')
    expect(findingNode?.data.role).toBe('verifier')
    expect(compactionNode?.data.role).toBe('compactor')
  })

  it('同一分支连续 3 次以上工具调用折叠为工具组，并可按组展开/收起', () => {
    const rootNode = makeCheckpoint({
      id: 'cp-root',
      node_type: 'PLAN',
      branch_name: 'main',
      payload: { root: true },
      state_snapshot: { active_goals: ['深度挖掘目标站点'], step_count: 0 },
    })
    const toolNodes = [1, 2, 3, 4].map((index) =>
      makeCheckpoint({
        id: `cp-replay-${index}`,
        parent_id: index === 1 ? 'cp-root' : `cp-replay-${index - 1}`,
        node_type: 'TOOL_CALL',
        branch_name: 'main',
        created_at: `2025-01-01T00:00:0${index}Z`,
        payload: {
          tool: 'replay_http',
          arguments: { method: 'GET', url: `https://target.example/api/${index}` },
          result: { status_code: 200 },
        },
      }),
    )
    const collapsed = buildGraph([rootNode, ...toolNodes])
    const groupId = 'group:main:cp-replay-1'
    const collapsedById = new Map(collapsed.nodes.map((node) => [node.id, node]))
    const groupNode = collapsedById.get(groupId)
    expect(groupNode?.type).toBe('toolGroup')
    expect(groupNode?.data.label).toBe('工具调用 × 4')
    expect(groupNode?.data.role).toBe('executor')
    expect(groupNode?.data.groupCount).toBe(4)
    expect(collapsedById.has('cp-replay-1')).toBe(false)
    expect(collapsedById.has('cp-replay-4')).toBe(false)
    expect(
      collapsed.edges.some(
        (edge) => edge.source === 'branch:main' && edge.target === groupId,
      ),
    ).toBe(true)

    const expanded = buildGraph([rootNode, ...toolNodes], {
      expandedGroups: new Set([groupId]),
    })
    const expandedById = new Map(expanded.nodes.map((node) => [node.id, node]))
    expect(expandedById.get(groupId)?.data.expanded).toBe(true)
    for (const toolNode of toolNodes) {
      expect(expandedById.has(toolNode.id)).toBe(true)
    }
    expect(
      expanded.edges.some((edge) => edge.source === groupId && edge.target === 'cp-replay-1'),
    ).toBe(true)
    expect(
      expanded.edges.some(
        (edge) => edge.source === 'cp-replay-1' && edge.target === 'cp-replay-2',
      ),
    ).toBe(true)
  })

  it('工具组节点可切换展开/收起，分支锚点使用自动规划/人工指令标题', () => {
    const onToggleGroup = vi.fn()
    const rootNode = makeCheckpoint({
      id: 'cp-root',
      node_type: 'PLAN',
      branch_name: 'main',
      payload: { root: true },
      state_snapshot: { active_goals: ['目标'], step_count: 0 },
    })
    const autoRoot = makeCheckpoint({
      id: 'cp-auto-root',
      parent_id: 'cp-root',
      node_type: 'PLAN',
      branch_name: 'auto-js',
      payload: { root: true, auto_branch: true, branch_title: '前端 JS 路由与接口提取' },
    })
    const autoTool = makeCheckpoint({
      id: 'cp-auto-tool',
      parent_id: 'cp-auto-root',
      node_type: 'TOOL_CALL',
      branch_name: 'auto-js',
      payload: { tool: 'replay_http', arguments: { method: 'GET', url: 'https://target.example/app.js' } },
    })
    const { nodes } = buildGraph([rootNode, autoRoot, autoTool])
    const autoAnchor = nodes.find((node) => node.id === 'branch:auto-js')
    expect(autoAnchor?.data.label).toBe('前端 JS 路由与接口提取')
    expect(autoAnchor?.data.badge).toBe('自动规划')

    const groupData = {
      checkpointId: 'cp-replay-4',
      kind: 'toolGroup' as const,
      nodeType: 'TOOL_CALL' as const,
      branchName: 'main',
      label: '工具调用 × 4',
      subtitle: 'replay_http',
      badge: '4 个',
      tone: 'ok' as const,
      createdAt: '2025-01-01T00:00:04Z',
      toolName: 'replay_http',
      statusCode: null,
      blocked: false,
      severity: null,
      role: 'executor' as const,
      groupId: 'group:main:cp-replay-1',
      groupCount: 4,
      groupChildren: ['cp-replay-1', 'cp-replay-2', 'cp-replay-3', 'cp-replay-4'],
      expanded: false,
      onToggleGroup,
    }
    const { rerender } = render(
      <div>
        <BranchNode data={autoAnchor?.data ?? groupData} showHandles={false} />
        <ToolGroupNode data={groupData} showHandles={false} />
      </div>,
    )
    expect(screen.getByText('前端 JS 路由与接口提取')).toBeInTheDocument()
    expect(screen.getByText('自动规划')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '展开工具调用组' }))
    expect(onToggleGroup).toHaveBeenCalledWith('group:main:cp-replay-1')
    rerender(
      <div>
        <ToolGroupNode data={{ ...groupData, expanded: true }} showHandles={false} />
      </div>,
    )
    expect(screen.getByRole('button', { name: '收起工具调用组' })).toBeInTheDocument()
  })

  it('describeCheckpoint 提取工具调用的状态码与拦截信息', () => {
    const presentation = describeCheckpoint(tool)
    expect(presentation.kind).toBe('tool')
    expect(presentation.label).toBe('http_request')
    expect(presentation.subtitle).toBe('POST https://target.example/api/orders')
    expect(presentation.statusCode).toBe(403)
    expect(presentation.blocked).toBe(true)
    expect(presentation.badge).toBe('已拦截')
    expect(presentation.tone).toBe('danger')
  })

  it('describeCheckpoint 提取漏洞等级与压缩摘要', () => {
    const findingPresentation = describeCheckpoint(finding)
    expect(findingPresentation.label).toBe('SQL 注入')
    expect(findingPresentation.severity).toBe('HIGH')
    expect(findingPresentation.tone).toBe('danger')

    const compactionPresentation = describeCheckpoint(compaction)
    expect(compactionPresentation.label).toBe('压缩历史上下文')
    expect(compactionPresentation.badge).toBe('压缩')

    const planPresentation = describeCheckpoint(plan)
    expect(planPresentation.label).toBe('规划探索步骤')
    expect(planPresentation.subtitle).toBe('确认鉴权')
  })

  it('4 个自定义节点组件可独立渲染', () => {
    const { nodes } = buildGraph([plan, tool, finding, compaction])
    const dataOf = (id: string) => {
      const node = nodes.find((item) => item.id === id)
      if (!node) {
        throw new Error(`missing node ${id}`)
      }
      return node.data
    }

    render(
      <div>
        <PlanNode data={dataOf('cp-plan')} showHandles={false} />
        <ToolCallNode data={dataOf('cp-tool')} showHandles={false} />
        <FindingNode data={dataOf('cp-finding')} showHandles={false} />
        <CompactionNode data={dataOf('cp-compact')} showHandles={false} />
      </div>,
    )

    expect(screen.getByText('规划探索步骤')).toBeInTheDocument()
    expect(screen.getByText('http_request')).toBeInTheDocument()
    expect(screen.getByText('安全护栏已拦截该请求')).toBeInTheDocument()
    expect(screen.getByText('SQL 注入')).toBeInTheDocument()
    expect(screen.getByText('严重级别：高危')).toBeInTheDocument()
    expect(screen.getByText('压缩历史上下文')).toBeInTheDocument()
  })
})
