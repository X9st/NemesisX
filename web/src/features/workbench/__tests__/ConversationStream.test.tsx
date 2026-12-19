import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ConversationStream } from '@/features/workbench/components/ConversationStream'
import { makeCheckpoint } from '@/test/fixtures'

const plan = makeCheckpoint({
  id: 'cp-plan',
  node_type: 'PLAN',
  created_at: '2025-01-01T00:00:01Z',
  state_snapshot: {
    working_memory_summary: '先检查订单接口 **鉴权** 与越权风险\n\n<script>alert(1)</script>',
    active_goals: ['确认订单接口鉴权'],
  },
  payload: { summary: '规划订单接口探索步骤' },
})

const successTool = makeCheckpoint({
  id: 'cp-tool-ok',
  parent_id: 'cp-plan',
  node_type: 'TOOL_CALL',
  created_at: '2025-01-01T00:00:02Z',
  payload: {
    tool: 'http_request',
    arguments: { method: 'POST', url: 'https://target.example/api/orders', body: '{"id":1}' },
    result: { status_code: 200, body_excerpt: '{"ok":true}' },
    duration_ms: 120,
  },
})

const sourceTool = makeCheckpoint({
  id: 'cp-tool-source',
  parent_id: 'cp-tool-ok',
  node_type: 'TOOL_CALL',
  created_at: '2025-01-01T00:00:03Z',
  payload: {
    tool: 'read_source',
    arguments: { file_path: 'app/orders.py' },
    result: { status_code: 200 },
    duration_ms: 8,
    source: 'def handler():\n    return "ok"',
  },
})

const blockedTool = makeCheckpoint({
  id: 'cp-tool-blocked',
  parent_id: 'cp-tool-source',
  node_type: 'TOOL_CALL',
  created_at: '2025-01-01T00:00:04Z',
  payload: {
    tool: 'delete_order',
    arguments: { method: 'DELETE', url: 'https://target.example/api/orders/1' },
    result: {
      status_code: 403,
      blocked: true,
      block_reason: 'READ_ONLY_BLOCKED',
      error: '',
    },
    duration_ms: 4,
  },
})

const human = makeCheckpoint({
  id: 'cp-human',
  parent_id: 'cp-tool-blocked',
  node_type: 'HUMAN_INTERVENTION',
  branch_name: 'cmd-abc123',
  created_at: '2025-01-01T00:00:05Z',
  payload: { instruction_override: '尝试大小写绕过 WAF 后重试' },
})

function renderStream(overrides: Partial<Parameters<typeof ConversationStream>[0]> = {}) {
  const onSelectCheckpoint = vi.fn()
  const onInspect = vi.fn()
  const props: Parameters<typeof ConversationStream>[0] = {
    checkpoints: [plan, successTool, sourceTool, blockedTool, human],
    selectedId: null,
    traffic: [],
    onSelectCheckpoint,
    onInspect,
    ...overrides,
  }
  return { ...render(<ConversationStream {...props} />), onSelectCheckpoint, onInspect }
}

describe('ConversationStream 对话流', () => {
  it('按时间顺序渲染推理、工具调用与人工指令气泡', () => {
    renderStream()
    const items = screen.getAllByTestId('conversation-item')
    expect(items.map((item) => item.getAttribute('data-node-type'))).toEqual([
      'PLAN',
      'TOOL_CALL',
      'TOOL_CALL',
      'TOOL_CALL',
      'HUMAN_INTERVENTION',
    ])
    expect(screen.getByText('尝试大小写绕过 WAF 后重试')).toBeInTheDocument()
    expect(screen.getByText('cmd-abc123')).toBeInTheDocument()
    expect(screen.getByText('规划引擎 · 推理')).toBeInTheDocument()
  })

  it('AI 推理摘要经过 Markdown 净化且不含可执行脚本节点', () => {
    const { container } = renderStream({ checkpoints: [plan] })
    expect(screen.getByText('鉴权').tagName).toBe('STRONG')
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelector('[onerror]')).toBeNull()
  })

  it('工具调用默认折叠为紧凑单行卡片，可展开入参结果并跳转流量/源码', () => {
    const { onSelectCheckpoint, onInspect } = renderStream()
    const cards = screen.getAllByTestId('tool-call-card')
    const okCard = cards[0]

    expect(okCard).toHaveTextContent('http_request')
    expect(okCard).toHaveTextContent('POST https://target.example/api/orders')
    expect(okCard).toHaveTextContent('120 ms')
    expect(within(okCard).getByLabelText('调用成功')).toBeInTheDocument()
    expect(within(okCard).queryByText('入参')).not.toBeInTheDocument()
    expect(within(okCard).queryByText('结果')).not.toBeInTheDocument()

    fireEvent.click(within(okCard).getByRole('button', { name: '展开工具调用 http_request' }))
    expect(within(okCard).getByText('入参')).toBeInTheDocument()
    expect(within(okCard).getByText('结果')).toBeInTheDocument()
    expect(okCard).toHaveTextContent('body_excerpt')
    expect(okCard).toHaveTextContent('/api/orders')
    expect(onSelectCheckpoint).toHaveBeenCalledWith('cp-tool-ok')

    fireEvent.click(within(okCard).getByRole('button', { name: '查看 HTTP 流量 http_request' }))
    expect(onInspect).toHaveBeenCalledWith(successTool, 'traffic')
  })

  it('源码类工具卡片可跳转源码，拦截失败显示失败状态与提示', () => {
    const { onInspect } = renderStream({ checkpoints: [sourceTool, blockedTool] })
    const cards = screen.getAllByTestId('tool-call-card')
    const sourceCard = cards[0]
    const blockedCard = cards[1]

    fireEvent.click(
      within(sourceCard).getByRole('button', { name: '查看源码 read_source' }),
    )
    expect(onInspect).toHaveBeenCalledWith(sourceTool, 'source')

    expect(within(blockedCard).getByLabelText('已被安全护栏拦截')).toBeInTheDocument()
    fireEvent.click(within(blockedCard).getByRole('button', { name: '展开工具调用 delete_order' }))
    expect(
      within(blockedCard).getByText('安全护栏已拦截该请求，未产生真实出站流量。'),
    ).toBeInTheDocument()
  })

  it('点击人工指令气泡选中对应节点，并渲染发送中的指令占位', () => {
    const { onSelectCheckpoint } = renderStream({
      checkpoints: [human],
      pendingInstruction: '补充测试订单导出接口',
    })
    fireEvent.click(screen.getByRole('button', { name: /尝试大小写绕过 WAF 后重试/ }))
    expect(onSelectCheckpoint).toHaveBeenCalledWith('cp-human')
    expect(screen.getByTestId('pending-instruction')).toHaveTextContent(
      '补充测试订单导出接口',
    )
  })
})
