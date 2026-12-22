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
    fireEvent.change(within(dialog).getByLabelText('测试目标与白名单范围（必填）'), {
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

  it('Token 预算与最大步数默认留空或填 0 表示不限制，提交 0 且不传 max_tokens', async () => {
    const { unmount } = renderDialog()
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.click(within(dialog).getByText('高级配置'))
    fireEvent.change(within(dialog).getByLabelText('任务名称'), {
      target: { value: '不限制预算' },
    })
    fireEvent.change(within(dialog).getByLabelText('测试目标与白名单范围（必填）'), {
      target: { value: 'https://shop.example.com' },
    })
    expect(within(dialog).getAllByText('留空或填 0 表示不限制').length).toBeGreaterThanOrEqual(2)
    expect(
      within(dialog).getByText('留空或填 0 表示不限制（由规划引擎自动研判收敛）'),
    ).toBeInTheDocument()

    fireEvent.change(within(dialog).getByLabelText('Token 预算'), { target: { value: '0' } })
    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    await waitFor(() => expect(engagementsApi.createEngagement).toHaveBeenCalledTimes(1))
    const body = engagementsApi.createEngagement.mock.calls[0]?.[1] as {
      safety_policy: Record<string, unknown>
    }
    expect(body.safety_policy.token_budget).toBe(0)
    expect(body.safety_policy.max_steps).toBe(0)
    expect(body.safety_policy.max_concurrency).toBe(3)
    expect(body.safety_policy.max_branches).toBe(0)
    expect(body.safety_policy).not.toHaveProperty('max_tokens')
    unmount()

    engagementsApi.createEngagement.mockClear()
    renderDialog()
    const secondDialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.click(within(secondDialog).getByText('高级配置'))
    fireEvent.change(within(secondDialog).getByLabelText('任务名称'), {
      target: { value: '默认不限制' },
    })
    fireEvent.change(within(secondDialog).getByLabelText('测试目标与白名单范围（必填）'), {
      target: { value: 'https://shop.example.com' },
    })
    fireEvent.click(within(secondDialog).getByRole('button', { name: '创建任务' }))
    await waitFor(() => expect(engagementsApi.createEngagement).toHaveBeenCalledTimes(1))
    const secondBody = engagementsApi.createEngagement.mock.calls[0]?.[1] as {
      safety_policy: Record<string, unknown>
    }
    expect(secondBody.safety_policy.token_budget).toBe(0)
    expect(secondBody.safety_policy.max_steps).toBe(0)
    expect(secondBody.safety_policy.max_concurrency).toBe(3)
    expect(secondBody.safety_policy.max_branches).toBe(0)
  })

  it('最大步数默认提交 0，支持调整 1~5 的最大并发分支数并校验非法值', async () => {
    const { unmount } = renderDialog()
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.click(within(dialog).getByText('高级配置'))
    fireEvent.change(within(dialog).getByLabelText('任务名称'), {
      target: { value: '不限步数' },
    })
    fireEvent.change(within(dialog).getByLabelText('测试目标与白名单范围（必填）'), {
      target: { value: 'https://shop.example.com' },
    })
    expect(within(dialog).getAllByText('留空或填 0 表示不限制').length).toBeGreaterThanOrEqual(2)
    expect(within(dialog).getByLabelText('最大并发分支数')).toHaveValue(3)
    expect(within(dialog).getByLabelText('最大探索分支数')).toHaveValue(0)
    fireEvent.change(within(dialog).getByLabelText('最大步数'), { target: { value: '0' } })
    fireEvent.change(within(dialog).getByLabelText('最大并发分支数'), {
      target: { value: '5' },
    })
    fireEvent.change(within(dialog).getByLabelText('最大探索分支数'), {
      target: { value: '20' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    await waitFor(() => expect(engagementsApi.createEngagement).toHaveBeenCalledTimes(1))
    const body = engagementsApi.createEngagement.mock.calls[0]?.[1] as {
      safety_policy: Record<string, unknown>
    }
    expect(body.safety_policy.max_steps).toBe(0)
    expect(body.safety_policy.max_concurrency).toBe(5)
    expect(body.safety_policy.max_branches).toBe(20)
    unmount()

    engagementsApi.createEngagement.mockClear()
    renderDialog()
    const secondDialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.click(within(secondDialog).getByText('高级配置'))
    fireEvent.change(within(secondDialog).getByLabelText('任务名称'), {
      target: { value: '默认步数' },
    })
    fireEvent.change(within(secondDialog).getByLabelText('测试目标与白名单范围（必填）'), {
      target: { value: 'https://shop.example.com' },
    })
    fireEvent.change(within(secondDialog).getByLabelText('最大并发分支数'), {
      target: { value: '6' },
    })
    fireEvent.click(within(secondDialog).getByRole('button', { name: '创建任务' }))
    expect(
      await screen.findByText('最大并发分支数必须为 1~5 的整数'),
    ).toBeInTheDocument()
    expect(engagementsApi.createEngagement).not.toHaveBeenCalled()
    fireEvent.change(within(secondDialog).getByLabelText('最大并发分支数'), {
      target: { value: '3' },
    })
    fireEvent.change(within(secondDialog).getByLabelText('最大探索分支数'), {
      target: { value: '-1' },
    })
    fireEvent.click(within(secondDialog).getByRole('button', { name: '创建任务' }))
    expect(
      await screen.findByText('最大探索分支数必须为不小于 0 的整数（留空或填 0 表示不限制）'),
    ).toBeInTheDocument()
    expect(engagementsApi.createEngagement).not.toHaveBeenCalled()
  })

  it('Token 预算为负数时提示校验错误且不提交', async () => {
    renderDialog()
    const dialog = await screen.findByRole('dialog', { name: '新建渗透任务' })
    fireEvent.click(within(dialog).getByText('高级配置'))
    fireEvent.change(within(dialog).getByLabelText('任务名称'), {
      target: { value: '非法预算' },
    })
    fireEvent.change(within(dialog).getByLabelText('测试目标与白名单范围（必填）'), {
      target: { value: 'https://shop.example.com' },
    })
    fireEvent.change(within(dialog).getByLabelText('Token 预算'), { target: { value: '-1' } })
    fireEvent.click(within(dialog).getByRole('button', { name: '创建任务' }))
    expect(
      await screen.findByText('Token 预算必须为不小于 0 的整数（留空或填 0 表示不限制）'),
    ).toBeInTheDocument()
    expect(engagementsApi.createEngagement).not.toHaveBeenCalled()
  })
})
