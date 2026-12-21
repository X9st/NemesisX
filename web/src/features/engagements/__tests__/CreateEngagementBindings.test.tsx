import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const engagementsApi = vi.hoisted(() => ({
  createEngagement: vi.fn(),
  updateEngagement: vi.fn(),
  deleteEngagement: vi.fn(),
}))
const extensionsApi = vi.hoisted(() => ({
  listSkills: vi.fn(),
  listMcpServers: vi.fn(),
  listCustomTools: vi.fn(),
  createSkill: vi.fn(),
  updateSkill: vi.fn(),
  deleteSkill: vi.fn(),
  importSkill: vi.fn(),
  createMcpServer: vi.fn(),
  updateMcpServer: vi.fn(),
  deleteMcpServer: vi.fn(),
  syncMcpServer: vi.fn(),
  createCustomTool: vi.fn(),
  updateCustomTool: vi.fn(),
  deleteCustomTool: vi.fn(),
}))
const runnersApi = vi.hoisted(() => ({ listRunners: vi.fn() }))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/engagements', () => engagementsApi)
vi.mock('@/api/extensions', () => extensionsApi)
vi.mock('@/api/runners', () => runnersApi)
vi.mock('@/stores/toastStore', () => toastMock)

import type { CustomToolOut, McpServerOut, SkillOut } from '@/api/types'
import { CreateEngagementDialog } from '@/features/engagements/CreateEngagementDialog'
import { makeEngagement, setAuthRole } from '@/test/fixtures'

const skills: SkillOut[] = [
  {
    id: 'skill-1',
    workspace_id: 'ws-1',
    name: '启用技能',
    description: '默认挂载的方法论',
    content: '# body',
    tags: [],
    source_type: 'manual',
    is_enabled: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  {
    id: 'skill-2',
    workspace_id: 'ws-1',
    name: '停用技能',
    description: '不默认挂载',
    content: '# body',
    tags: [],
    source_type: 'manual',
    is_enabled: false,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
]

const mcpServers: McpServerOut[] = [
  {
    id: 'mcp-1',
    workspace_id: 'ws-1',
    name: '资产 MCP',
    description: '',
    transport: 'streamable_http',
    endpoint_url: 'https://mcp.example.test/mcp',
    secret_id: null,
    is_enabled: true,
    cached_tools: [],
    last_synced_at: null,
    status: 'UNKNOWN',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
]

const customTools: CustomToolOut[] = [
  {
    id: 'tool-1',
    workspace_id: 'ws-1',
    name: 'ffuf_fuzz',
    description: '目录枚举',
    parameters_schema: { type: 'object', properties: { target: { type: 'string' } } },
    command_template: 'ffuf -u {{target}}',
    requires_active_mode: true,
    is_enabled: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
]

function renderDialog() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <CreateEngagementDialog open workspaceId="ws-1" onClose={vi.fn()} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  extensionsApi.listSkills.mockResolvedValue(skills)
  extensionsApi.listMcpServers.mockResolvedValue(mcpServers)
  extensionsApi.listCustomTools.mockResolvedValue(customTools)
  runnersApi.listRunners.mockResolvedValue([])
  engagementsApi.createEngagement.mockResolvedValue(
    makeEngagement({ id: 'eng-new', name: '挂载测试' }),
  )
})

describe('CreateEngagementDialog 技能与工具挂载', () => {
  it('默认勾选已启用项，取消勾选后提交显式绑定列表', async () => {
    renderDialog()
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.click(within(dialog).getByText('高级配置'))

    const skillCheckbox = await within(dialog).findByRole('checkbox', {
      name: '挂载技能 启用技能',
    })
    expect(skillCheckbox).toBeChecked()
    expect(
      within(dialog).queryByRole('checkbox', { name: '挂载技能 停用技能' }),
    ).not.toBeInTheDocument()
    expect(within(dialog).getByRole('checkbox', { name: '挂载 MCP 资产 MCP' })).toBeChecked()
    expect(within(dialog).getByRole('checkbox', { name: '挂载工具 ffuf_fuzz' })).toBeChecked()

    fireEvent.click(skillCheckbox)
    expect(skillCheckbox).not.toBeChecked()

    fireEvent.change(within(dialog).getByLabelText('任务名称'), {
      target: { value: '挂载测试' },
    })
    fireEvent.change(within(dialog).getByLabelText('测试目标与授权范围'), {
      target: { value: '仅测试 https://shop.example.com' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    await waitFor(() =>
      expect(engagementsApi.createEngagement).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          name: '挂载测试',
          skill_ids: [],
          mcp_server_ids: ['mcp-1'],
          custom_tool_ids: ['tool-1'],
        }),
      ),
    )
  })
})
