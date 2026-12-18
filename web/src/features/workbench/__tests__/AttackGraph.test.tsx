import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { CompactionNode } from '@/features/workbench/components/nodes/CompactionNode'
import { FindingNode } from '@/features/workbench/components/nodes/FindingNode'
import { PlanNode } from '@/features/workbench/components/nodes/PlanNode'
import { ToolCallNode } from '@/features/workbench/components/nodes/ToolCallNode'
import {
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

  it('生成 4 类节点、父子边与分层坐标', () => {
    const { nodes, edges } = buildGraph([compaction, finding, tool, plan])
    expect(nodes).toHaveLength(4)
    expect(edges).toHaveLength(3)

    const byId = new Map(nodes.map((node) => [node.id, node]))
    expect(byId.get('cp-plan')?.type).toBe('plan')
    expect(byId.get('cp-tool')?.type).toBe('tool')
    expect(byId.get('cp-finding')?.type).toBe('finding')
    expect(byId.get('cp-compact')?.type).toBe('compaction')

    expect(byId.get('cp-plan')?.position.x).toBe(0)
    expect(byId.get('cp-tool')?.position.x).toBe(280)
    expect(byId.get('cp-finding')?.position.x).toBe(560)
    expect(byId.get('cp-compact')?.position.x).toBe(840)

    const branchEdge = edges.find((edge) => edge.target === 'cp-finding')
    expect(branchEdge?.animated).toBe(true)
    const mainEdge = edges.find((edge) => edge.target === 'cp-tool')
    expect(mainEdge?.animated).toBe(false)
  })

  it('describeCheckpoint 提取工具调用的状态码与拦截信息', () => {
    const presentation = describeCheckpoint(tool)
    expect(presentation.kind).toBe('tool')
    expect(presentation.label).toBe('http_request')
    expect(presentation.subtitle).toBe('POST https://target.example/api/orders')
    expect(presentation.statusCode).toBe(403)
    expect(presentation.blocked).toBe(true)
    expect(presentation.badge).toBe('BLOCKED')
    expect(presentation.tone).toBe('danger')
  })

  it('describeCheckpoint 提取漏洞等级与压缩摘要', () => {
    const findingPresentation = describeCheckpoint(finding)
    expect(findingPresentation.label).toBe('SQL 注入')
    expect(findingPresentation.severity).toBe('HIGH')
    expect(findingPresentation.tone).toBe('danger')

    const compactionPresentation = describeCheckpoint(compaction)
    expect(compactionPresentation.label).toBe('压缩历史上下文')
    expect(compactionPresentation.badge).toBe('COMPACT')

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
    expect(screen.getByText('网关已拦截该请求')).toBeInTheDocument()
    expect(screen.getByText('SQL 注入')).toBeInTheDocument()
    expect(screen.getByText('严重级别：HIGH')).toBeInTheDocument()
    expect(screen.getByText('压缩历史上下文')).toBeInTheDocument()
  })
})
