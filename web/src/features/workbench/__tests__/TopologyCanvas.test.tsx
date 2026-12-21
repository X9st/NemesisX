import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const flowState = vi.hoisted(() => ({
  props: null as null | Record<string, unknown>,
  setCenter: vi.fn(),
}))

vi.mock('@xyflow/react', async () => {
  const React = await import('react')
  function ReactFlow(props: Record<string, unknown>) {
    flowState.props = props
    React.useEffect(() => {
      ;(props.onInit as ((instance: { setCenter: typeof flowState.setCenter }) => void) | undefined)?.(
        { setCenter: flowState.setCenter },
      )
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [])
    const nodes = (props.nodes as Array<Record<string, unknown>>) ?? []
    const nodeTypes = (props.nodeTypes as Record<string, unknown>) ?? {}
    return React.createElement(
      'div',
      { 'data-testid': 'react-flow', 'aria-label': props['aria-label'] as string },
      nodes.map((node) => {
        const data = node.data as Record<string, unknown>
        const component = nodeTypes[String(node.type)] as
          | ((p: Record<string, unknown>) => unknown)
          | undefined
        return React.createElement(
          'div',
          {
            key: String(node.id),
            'data-testid': `rf-node-${String(node.id)}`,
            onClick: () => {
              ;(props.onNodeClick as ((event: unknown, n: unknown) => void) | undefined)?.(
                {},
                node,
              )
            },
          },
          component
            ? React.createElement(component as never, {
                data,
                selected: node.selected,
                showHandles: false,
              })
            : String(data.label ?? node.id),
        )
      }),
    )
  }
  return {
    ReactFlow,
    Background: () => null,
    Controls: () => null,
    Handle: () => null,
    Position: { Left: 'left', Right: 'right', Top: 'top', Bottom: 'bottom' },
  }
})

import {
  DEFAULT_TOPOLOGY_ZOOM,
  MAX_TOPOLOGY_ZOOM,
  MIN_TOPOLOGY_ZOOM,
  TopologyCanvas,
} from '@/features/workbench/components/TopologyCanvas'
import { makeCheckpoint } from '@/test/fixtures'

const rootNode = makeCheckpoint({
  id: 'cp-root',
  node_type: 'PLAN',
  branch_name: 'main',
  payload: { root: true },
  state_snapshot: { active_goals: ['深度挖掘目标站点'], step_count: 0 },
})

const autoRoot = makeCheckpoint({
  id: 'cp-auto-root',
  parent_id: 'cp-root',
  node_type: 'PLAN',
  branch_name: 'auto-js',
  created_at: '2025-01-01T00:00:02Z',
  payload: { root: true, auto_branch: true, branch_title: '前端 JS 路由与接口提取' },
})

const autoTool = makeCheckpoint({
  id: 'cp-auto-tool',
  parent_id: 'cp-auto-root',
  node_type: 'TOOL_CALL',
  branch_name: 'auto-js',
  created_at: '2025-01-01T00:00:03Z',
  payload: {
    tool: 'replay_http',
    arguments: { method: 'GET', url: 'https://target.example/assets/app.js' },
    result: { status_code: 200 },
  },
})

const branchMeta = [
  {
    id: 'br-auto-1',
    engagement_id: 'eng-1',
    branch_name: 'auto-js',
    title: '前端 JS 路由与接口提取',
    objective: '拉取 app.js 提取 API 路由',
    source: 'AUTO' as const,
    status: 'RUNNING' as const,
    priority: 10,
    steps: 1,
    summary: null,
    created_at: '2025-01-01T00:00:02Z',
    updated_at: '2025-01-01T00:00:03Z',
  },
]

beforeEach(() => {
  flowState.props = null
  flowState.setCenter.mockClear()
})

describe('TopologyCanvas 拓扑树画布', () => {
  it('以可读默认缩放启动、聚焦根节点，点击节点按 checkpointId 打开详情', async () => {
    const onSelect = vi.fn()
    render(
      <TopologyCanvas
        checkpoints={[rootNode, autoRoot, autoTool]}
        branches={branchMeta}
        selectedId={null}
        onSelect={onSelect}
      />,
    )
    const props = flowState.props
    expect(props).not.toBeNull()
    expect(props?.fitView).toBeUndefined()
    expect((props?.defaultViewport as { zoom: number }).zoom).toBe(DEFAULT_TOPOLOGY_ZOOM)
    expect(DEFAULT_TOPOLOGY_ZOOM).toBeGreaterThanOrEqual(0.85)
    expect(DEFAULT_TOPOLOGY_ZOOM).toBeLessThanOrEqual(1)
    expect(props?.minZoom).toBe(MIN_TOPOLOGY_ZOOM)
    expect(props?.maxZoom).toBe(MAX_TOPOLOGY_ZOOM)
    expect(screen.getByText('前端 JS 路由与接口提取')).toBeInTheDocument()
    expect(screen.getByText('自动规划')).toBeInTheDocument()

    await waitFor(() =>
      expect(flowState.setCenter).toHaveBeenCalledWith(
        112,
        40,
        expect.objectContaining({ zoom: DEFAULT_TOPOLOGY_ZOOM }),
      ),
    )

    const branchNode = screen.getByTestId('rf-node-branch:auto-js')
    fireEvent.click(branchNode)
    expect(onSelect).toHaveBeenCalledWith('cp-auto-root')

    onSelect.mockClear()
    fireEvent.click(screen.getByTestId('rf-node-cp-auto-tool'))
    expect(onSelect).toHaveBeenCalledWith('cp-auto-tool')
  })

  it('连续工具调用按分支折叠，点击组内按钮可展开显示工具节点', async () => {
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
    const onSelect = vi.fn()
    render(
      <TopologyCanvas
        checkpoints={[rootNode, ...toolNodes]}
        selectedId={null}
        onSelect={onSelect}
      />,
    )
    expect(screen.getByText('工具调用 × 4')).toBeInTheDocument()
    expect(screen.queryByTestId('rf-node-cp-replay-1')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '展开工具调用组' }))
    expect(await screen.findByTestId('rf-node-cp-replay-1')).toBeInTheDocument()
    expect(screen.getByTestId('rf-node-cp-replay-4')).toBeInTheDocument()
    expect(onSelect).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: '收起工具调用组' }))
    expect(screen.queryByTestId('rf-node-cp-replay-1')).not.toBeInTheDocument()
  })

  it('无检查点时展示空状态与启动按钮', () => {
    const onStart = vi.fn()
    render(
      <TopologyCanvas
        checkpoints={[]}
        selectedId={null}
        onSelect={vi.fn()}
        canStart
        startLabel="立即启动任务"
        onStart={onStart}
      />,
    )
    const button = screen.getByRole('button', { name: '立即启动任务' })
    fireEvent.click(button)
    expect(onStart).toHaveBeenCalledTimes(1)
  })
})
