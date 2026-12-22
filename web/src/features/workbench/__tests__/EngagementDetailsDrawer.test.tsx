import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const extensionsApi = vi.hoisted(() => ({
  listSkills: vi.fn(),
  listMcpServers: vi.fn(),
  listCustomTools: vi.fn(),
}))
const engagementApi = vi.hoisted(() => ({
  listEngagementGoals: vi.fn(),
  listEngagementConstraints: vi.fn(),
  listEngagementScopeRules: vi.fn(),
  updateEngagement: vi.fn(),
}))

vi.mock('@/api/extensions', () => extensionsApi)
vi.mock('@/api/engagements', () => engagementApi)

import { EngagementDetailsDrawer } from '@/features/workbench/components/EngagementDetailsDrawer'
import { makeEngagement } from '@/test/fixtures'

function renderDrawer(onEdit = vi.fn()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <EngagementDetailsDrawer
        open
        engagement={makeEngagement({
          id: 'eng-1',
          workspace_id: 'ws-1',
          name: '订单系统评估',
          description: '测试 https://target.example 授权范围',
          operation_mode: 'ACTIVE_VERIFY',
          safety_policy: {
            note: '第一行指令\n第二行指令\n第三行指令',
            max_steps: 0,
            token_budget: 0,
            max_concurrency: 2,
          },
          runner_selector: { pool: 'default' },
          skill_ids: ['skill-1'],
          mcp_server_ids: ['mcp-1'],
          custom_tool_ids: ['tool-1'],
        })}
        onClose={vi.fn()}
        onEdit={onEdit}
      />
    </QueryClientProvider>,
  )
  return { ...view, onEdit }
}

beforeEach(() => {
  vi.clearAllMocks()
  extensionsApi.listSkills.mockResolvedValue([
    {
      id: 'skill-1',
      workspace_id: 'ws-1',
      name: 'src-hunt',
      description: '深度挖掘方法论',
      content: '# body',
      tags: [],
      source_type: 'manual',
      is_enabled: true,
      created_at: '2025-01-01T00:00:00Z',
      updated_at: '2025-01-01T00:00:00Z',
    },
  ])
  extensionsApi.listMcpServers.mockResolvedValue([
    {
      id: 'mcp-1',
      workspace_id: 'ws-1',
      name: '资产测绘 MCP',
      description: '',
      transport: 'streamable_http',
      endpoint_url: 'https://mcp.example.test/mcp',
      secret_id: null,
      is_enabled: true,
      cached_tools: [],
      last_synced_at: null,
      status: 'UNKNOWN',
      created_at: '2025-01-01T00:00:00Z',
      updated_at: '2025-01-01T00:00:00Z',
    },
  ])
  extensionsApi.listCustomTools.mockResolvedValue([
    {
      id: 'tool-1',
      workspace_id: 'ws-1',
      name: 'ffuf_fuzz',
      description: '目录枚举',
      parameters_schema: { type: 'object', properties: {} },
      command_template: 'ffuf -u {{target}}',
      requires_active_mode: true,
      is_enabled: true,
      created_at: '2025-01-01T00:00:00Z',
      updated_at: '2025-01-01T00:00:00Z',
    },
  ])
  engagementApi.listEngagementGoals.mockResolvedValue([])
  engagementApi.listEngagementConstraints.mockResolvedValue([])
  engagementApi.listEngagementScopeRules.mockResolvedValue([])
})

describe('EngagementDetailsDrawer 任务详情抽屉', () => {
  it('展示完整指令备注、授权范围、运行配置与已挂载扩展', async () => {
    renderDrawer()
    const drawer = screen.getByRole('dialog', { name: '任务详情与配置' })
    expect(within(drawer).getByText('订单系统评估')).toBeInTheDocument()
    expect(within(drawer).getByText('任务描述与指令备注')).toBeInTheDocument()
    const note = within(drawer).getByTestId('engagement-details-note')
    expect(note.textContent).toContain('第一行指令\n第二行指令\n第三行指令')
    expect(note).toHaveClass('whitespace-pre-wrap')

    expect(within(drawer).getByText('测试目标与授权范围规则')).toBeInTheDocument()
    expect(within(drawer).getByText('target.example')).toBeInTheDocument()

    expect(within(drawer).getByText('运行配置')).toBeInTheDocument()
    expect(within(drawer).getByText('允许漏洞验证')).toBeInTheDocument()
    expect(within(drawer).getByText('pool=default')).toBeInTheDocument()
    const text = drawer.textContent ?? ''
    expect(text).toContain('并发数')
    expect(text).toContain('不限制')

    expect(await within(drawer).findByText('src-hunt')).toBeInTheDocument()
    expect(await within(drawer).findByText('资产测绘 MCP')).toBeInTheDocument()
    expect(await within(drawer).findByText('ffuf_fuzz')).toBeInTheDocument()
  })

  it('右上角「编辑配置」快捷按钮触发回调', () => {
    const { onEdit } = renderDrawer()
    fireEvent.click(screen.getByRole('button', { name: '编辑配置' }))
    expect(onEdit).toHaveBeenCalledTimes(1)
  })

  it('可切换到「目标与约束」管理视图', async () => {
    renderDrawer()
    const drawer = screen.getByRole('dialog', { name: '任务详情与配置' })
    fireEvent.click(within(drawer).getByRole('tab', { name: '目标与约束' }))

    expect(await within(drawer).findByTestId('engagement-planning-panel')).toBeInTheDocument()
    expect(within(drawer).getByText('目标管理')).toBeInTheDocument()
    expect(within(drawer).getByText('操作约束')).toBeInTheDocument()
    expect(within(drawer).getByText('任务级资产拦截 / 允许')).toBeInTheDocument()
    expect(await within(drawer).findByText('尚未登记最终目标，可在上方快捷新增，或启动任务后由 Planner 自动拆解。')).toBeInTheDocument()
  })
})
