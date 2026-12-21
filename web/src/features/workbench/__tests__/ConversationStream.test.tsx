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

const verifyTool = makeCheckpoint({
  id: 'cp-tool-verify',
  parent_id: 'cp-tool-blocked',
  node_type: 'TOOL_CALL',
  created_at: '2025-01-01T00:00:04.5Z',
  payload: {
    tool: 'replay_playbook',
    arguments: { playbook_id: 'pb-1' },
    result: { status_code: 200, verdict: 'STILL_VULNERABLE' },
    duration_ms: 25,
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
  it('按时间顺序渲染推理、工具调用与人工指令卡片', () => {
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
    expect(screen.getAllByText('cmd-abc123').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('规划引擎')).toBeInTheDocument()
    // 过程记录不再渲染头像，默认折叠为紧凑单行
    expect(screen.queryByText('工具调用')).not.toBeInTheDocument()
    const thoughtRow = screen.getByTestId('thought-process-row')
    expect(thoughtRow).toHaveTextContent('规划引擎')
    expect(thoughtRow).toHaveTextContent('先检查订单接口')
  })

  it('顶部元信息栏展示分支/会话名、模型标签、Token 与总耗时', () => {
    renderStream({
      checkpoints: [plan, successTool],
      sessionName: '订单评估',
      branchName: 'main',
      modelLabel: 'deepseek-flash',
      tokenUsage: { prompt_tokens: 1200, cached_tokens: 600, completion_tokens: 300 },
    })
    const bar = screen.getByTestId('conversation-meta-bar')
    expect(bar).toHaveTextContent('主路径')
    expect(bar).toHaveTextContent('订单评估')
    expect(bar).toHaveTextContent('deepseek-flash')
    expect(bar).toHaveTextContent('入 1.2K · 缓 600 · 出 300')
    expect(bar).toHaveTextContent('耗时 1.00 s')
  })

  it('思考过程单行折叠可原地展开，Markdown 经过净化且无脚本', () => {
    const { container } = renderStream({ checkpoints: [plan] })
    expect(screen.queryByText('鉴权')).not.toBeInTheDocument()
    const row = screen.getByTestId('thought-process-row')
    fireEvent.click(within(row).getByRole('button', { name: /展开思考过程/ }))
    const detail = screen.getByTestId('thought-detail')
    expect(detail).toHaveClass('conversation-summary-card', 'bg-slate-50/80', 'text-sm', 'leading-relaxed')
    expect(within(detail).getByText('鉴权').tagName).toBe('STRONG')
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelector('[onerror]')).toBeNull()
  })

  it('工具调用默认折叠为无边框单行，点击行原地展开精简结果，详情图标呼出节点详情', () => {
    const { onSelectCheckpoint, onInspect } = renderStream()
    const cards = screen.getAllByTestId('tool-call-card')
    const okCard = cards[0]

    expect(okCard).toHaveTextContent('http_request')
    expect(within(okCard).getByText('http_request')).toHaveClass('text-slate-900')
    expect(within(okCard).getByText('POST https://target.example/api/orders')).toHaveClass(
      'text-slate-700',
    )
    expect(within(okCard).getByText('120 ms')).toHaveClass('text-slate-600')
    expect(okCard).toHaveTextContent('POST https://target.example/api/orders')
    expect(okCard).toHaveTextContent('120 ms')
    expect(within(okCard).getByLabelText('调用成功')).toBeInTheDocument()
    expect(okCard).not.toHaveClass('border')
    expect(okCard).not.toHaveTextContent('工具调用')
    expect(within(okCard).queryByTestId('tool-call-result')).not.toBeInTheDocument()

    fireEvent.click(within(okCard).getByRole('button', { name: '展开工具调用 http_request' }))
    const result = within(okCard).getByTestId('tool-call-result')
    expect(result).toHaveTextContent('请求：')
    expect(result).toHaveTextContent('结果：')
    expect(result).toHaveTextContent('{"ok":true}')
    expect(result).toHaveTextContent('/api/orders')
    expect(result).toHaveClass('conversation-summary-card')
    expect(onSelectCheckpoint).not.toHaveBeenCalled()

    const detailButton = within(okCard).getByRole('button', {
      name: '查看节点详情 http_request',
    })
    expect(detailButton).toHaveClass('opacity-0', 'group-hover:opacity-100')
    fireEvent.click(detailButton)
    expect(onSelectCheckpoint).toHaveBeenCalledWith('cp-tool-ok')

    fireEvent.click(within(okCard).getByRole('button', { name: '查看 HTTP 流量 http_request' }))
    expect(onInspect).toHaveBeenCalledWith(successTool, 'traffic')
  })

  it('最终结论与阶段性总结使用浅灰底色高可读性卡片', () => {
    const finalPlan = makeCheckpoint({
      id: 'cp-final',
      parent_id: 'cp-plan',
      node_type: 'PLAN',
      created_at: '2025-01-01T00:00:06Z',
      payload: { finalized: true, summary: '## 结论\n- 发现一处未授权访问' },
      state_snapshot: { working_memory_summary: '## 结论\n- 发现一处未授权访问' },
    })
    const compaction = makeCheckpoint({
      id: 'cp-compact',
      parent_id: 'cp-final',
      node_type: 'COMPACTION',
      created_at: '2025-01-01T00:00:07Z',
      payload: { summary: '### 阶段摘要\n- 已确认 2 个入口' },
      state_snapshot: { working_memory_summary: '### 阶段摘要\n- 已确认 2 个入口' },
    })
    renderStream({ checkpoints: [finalPlan, compaction] })
    const finalCard = screen.getByText('最终结论').closest('[data-testid="conversation-item"]')
    expect(finalCard).toHaveClass(
      'conversation-summary-card',
      'bg-slate-50/80',
      'text-sm',
      'leading-relaxed',
    )
    expect(finalCard).not.toHaveClass('border')
    expect(screen.getByText('发现一处未授权访问')).toBeInTheDocument()
    const compactionCard = screen.getByText('阶段性总结').closest('[data-testid="conversation-item"]')
    expect(compactionCard).toHaveClass('conversation-summary-card')
    expect(screen.getByText('已确认 2 个入口')).toBeInTheDocument()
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

  it('工具调用行不渲染角色与分支胶囊，归属信息收进悬停提示与展开详情', () => {
    const branchTool = makeCheckpoint({
      id: 'cp-tool-branch',
      parent_id: 'cp-tool-verify',
      node_type: 'TOOL_CALL',
      branch_name: 'auto-8abecd7',
      created_at: '2025-01-01T00:00:04.8Z',
      payload: {
        tool: 'http_request',
        arguments: { method: 'GET', url: 'https://target.example/api/users' },
        result: { status_code: 200 },
        duration_ms: 10,
      },
    })
    renderStream({ checkpoints: [successTool, verifyTool, branchTool] })
    const cards = screen.getAllByTestId('tool-call-card')
    const execCard = cards[0]
    const verifyCard = cards[1]
    const branchCard = cards[2]

    expect(within(execCard).queryByText('执行引擎')).not.toBeInTheDocument()
    expect(within(verifyCard).queryByText('验证引擎')).not.toBeInTheDocument()
    const execToggle = within(execCard).getByRole('button', {
      name: '展开工具调用 http_request',
    })
    expect(execToggle).toHaveAttribute('title', expect.stringContaining('发起角色：执行引擎'))
    const verifyToggle = within(verifyCard).getByRole('button', {
      name: '展开工具调用 replay_playbook',
    })
    expect(verifyToggle).toHaveAttribute('title', expect.stringContaining('发起角色：验证引擎'))

    expect(within(branchCard).queryByText('auto-8abecd7')).not.toBeInTheDocument()
    const branchToggle = within(branchCard).getByRole('button', {
      name: '展开工具调用 http_request',
    })
    expect(branchToggle).toHaveAttribute('title', expect.stringContaining('探索路径：auto-8abecd7'))
    fireEvent.click(branchToggle)
    const branchDetail = within(branchCard).getByTestId('tool-call-result')
    expect(branchDetail).toHaveTextContent('执行引擎')
    expect(branchDetail).toHaveTextContent('auto-8abecd7')
  })

  it('人工干预卡片绑定附件时渲染附件行（文件名/大小/已注入上下文/摘要），无附件不渲染', () => {
    const humanWithAttachment = makeCheckpoint({
      id: 'cp-human-attach',
      parent_id: 'cp-tool-blocked',
      node_type: 'HUMAN_INTERVENTION',
      branch_name: 'cmd-attach',
      created_at: '2025-01-01T00:00:06Z',
      payload: {
        instruction_override: '结合抓包文件分析订单接口',
        attachments: [
          {
            id: 'att-1',
            filename: 'orders.har',
            content_type: 'application/json',
            size_bytes: 12 * 1024,
            sha256: 'abc123',
            object_key: 'eng-1/att-1',
            text_excerpt: 'GET /api/orders?id=1',
          },
          {
            id: 'att-2',
            size_bytes: 12,
          },
        ],
      },
    })
    const attached = renderStream({ checkpoints: [humanWithAttachment] })
    const rows = screen.getAllByTestId('intervention-attachment')
    expect(rows).toHaveLength(1)
    expect(rows[0]).toHaveTextContent('orders.har')
    expect(rows[0]).toHaveTextContent('12.0 KB')
    expect(rows[0]).toHaveTextContent('已注入上下文')
    expect(rows[0]).toHaveTextContent('GET /api/orders?id=1')
    expect(screen.getByText('结合抓包文件分析订单接口')).toBeInTheDocument()
    attached.unmount()

    renderStream({ checkpoints: [human] })
    expect(screen.queryByTestId('intervention-attachment')).not.toBeInTheDocument()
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
