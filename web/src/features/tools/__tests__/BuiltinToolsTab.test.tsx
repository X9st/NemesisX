import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  listBuiltinTools: vi.fn(),
  updateBuiltinTool: vi.fn(),
  resetBuiltinTool: vi.fn(),
  listSkills: vi.fn(),
  createSkill: vi.fn(),
  updateSkill: vi.fn(),
  deleteSkill: vi.fn(),
  importSkill: vi.fn(),
  listMcpServers: vi.fn(),
  createMcpServer: vi.fn(),
  updateMcpServer: vi.fn(),
  deleteMcpServer: vi.fn(),
  syncMcpServer: vi.fn(),
  listCustomTools: vi.fn(),
  createCustomTool: vi.fn(),
  updateCustomTool: vi.fn(),
  deleteCustomTool: vi.fn(),
}))
const settingsApi = vi.hoisted(() => ({ listSecrets: vi.fn() }))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/extensions', () => api)
vi.mock('@/api/settings', () => settingsApi)
vi.mock('@/stores/toastStore', () => toastMock)

import type { BuiltinToolOut } from '@/api/types'
import { ToolsPage } from '@/features/tools/ToolsPage'
import { setAuthRole } from '@/test/fixtures'

const replay: BuiltinToolOut = {
  name: 'replay_http',
  display_name: 'HTTP 流量重放',
  description:
    '通过扫描节点的安全护栏网关重放单次 HTTP 请求，自动执行作用域与操作模式校验，并记录请求证据摘要。',
  category: '漏洞验证',
  bound_roles: ['执行引擎'],
  requires_active_mode: true,
  parameters_schema: {
    type: 'object',
    properties: {
      method: { type: 'string', description: 'HTTP 方法，如 GET / POST' },
      url: { type: 'string', description: '目标 URL' },
    },
    required: ['method', 'url'],
  },
  call_count: 3,
  is_enabled: true,
  custom_prompt: null,
  is_core: true,
}

const searchAssets: BuiltinToolOut = {
  name: 'search_assets',
  display_name: '资产库检索',
  description: '使用资产检索 DSL 在当前工作空间内按类型、主机、端口、标签与风险值等条件检索资产清单。',
  category: '资产与漏洞管理',
  bound_roles: ['规划引擎', '执行引擎'],
  requires_active_mode: false,
  parameters_schema: {
    type: 'object',
    properties: { query: { type: 'string' } },
    required: ['query'],
  },
  call_count: 0,
  is_enabled: true,
  custom_prompt: null,
  is_core: false,
}

const memorySearch: BuiltinToolOut = {
  name: 'memory_search',
  display_name: '经验记忆检索',
  description: '从跨任务经验库中语义检索脱敏后的历史测试策略与漏洞经验，为规划与执行提供参考。',
  category: '编排协作',
  bound_roles: ['规划引擎', '执行引擎'],
  requires_active_mode: false,
  parameters_schema: { type: 'object', properties: {}, required: [] },
  call_count: 1,
  is_enabled: false,
  custom_prompt: '仅复盘时调用',
  is_core: false,
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <ToolsPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.listBuiltinTools.mockResolvedValue([replay, searchAssets, memorySearch])
  api.updateBuiltinTool.mockImplementation(async (_wid: string, name: string, body: Record<string, unknown>) => {
    const existing = [replay, searchAssets, memorySearch].find((item) => item.name === name)
    return { ...(existing ?? replay), ...body }
  })
  api.resetBuiltinTool.mockImplementation(async (_wid: string, name: string) => {
    const existing = [replay, searchAssets, memorySearch].find((item) => item.name === name)
    return { ...(existing ?? replay), is_enabled: true, custom_prompt: null }
  })
  settingsApi.listSecrets.mockResolvedValue([])
})

describe('系统内置工具 Tab', () => {
  it('默认展示系统内置工具与三 Tab，卡片包含统计、角色与安全模式标签', async () => {
    renderPage()
    expect(screen.getByRole('tab', { name: /系统内置工具/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.getByRole('tab', { name: /MCP 服务/ })).toHaveAttribute(
      'aria-selected',
      'false',
    )
    expect(screen.getByRole('tab', { name: /自定义工具/ })).toBeInTheDocument()

    await screen.findByText('共 3 个内置工具')
    expect(screen.getByText('HTTP 流量重放')).toBeInTheDocument()
    expect(screen.getAllByText('内置').length).toBe(3)
    expect(screen.getByText('调用 3 次')).toBeInTheDocument()
    expect(screen.getAllByText('规划引擎').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('已停用')).toBeInTheDocument()
    const replayCard = screen.getByRole('button', { name: '查看内置工具 HTTP 流量重放' })
    expect(replayCard).toHaveTextContent('replay_http · 漏洞验证')
    expect(within(replayCard).getByText('需漏洞验证')).toBeInTheDocument()
    const assetsCard = screen.getByRole('button', { name: '查看内置工具 资产库检索' })
    expect(within(assetsCard).getByText('只读可用')).toBeInTheDocument()
  })

  it('支持按名称/中文描述/绑定角色实时搜索与安全模式筛选', async () => {
    renderPage()
    await screen.findByText('共 3 个内置工具')
    const search = screen.getByLabelText('搜索内置工具')
    fireEvent.change(search, { target: { value: '规划引擎' } })
    expect(screen.queryByText('HTTP 流量重放')).not.toBeInTheDocument()
    expect(screen.getByText('资产库检索')).toBeInTheDocument()
    expect(screen.getByText('经验记忆检索')).toBeInTheDocument()
    expect(screen.getByText('· 已筛选 2 个')).toBeInTheDocument()

    fireEvent.change(search, { target: { value: '证据摘要' } })
    expect(screen.getByText('HTTP 流量重放')).toBeInTheDocument()
    expect(screen.queryByText('资产库检索')).not.toBeInTheDocument()

    fireEvent.change(search, { target: { value: '' } })
    fireEvent.change(screen.getByLabelText('按安全模式筛选'), {
      target: { value: 'readonly' },
    })
    expect(screen.queryByText('HTTP 流量重放')).not.toBeInTheDocument()
    expect(screen.getByText('资产库检索')).toBeInTheDocument()
    expect(screen.getByText('经验记忆检索')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('按安全模式筛选'), {
      target: { value: 'active' },
    })
    expect(screen.getByText('HTTP 流量重放')).toBeInTheDocument()
    expect(screen.queryByText('资产库检索')).not.toBeInTheDocument()
  })

  it('点击卡片打开详情抽屉，结构化展示参数并保存调用提示词', async () => {
    renderPage()
    await screen.findByText('共 3 个内置工具')
    fireEvent.click(screen.getByRole('button', { name: '查看内置工具 HTTP 流量重放' }))
    const drawer = await screen.findByRole('dialog', { name: 'HTTP 流量重放' })
    expect(drawer).toHaveTextContent('replay_http · 漏洞验证')
    expect(drawer).toHaveTextContent('需漏洞验证')
    expect(drawer).toHaveTextContent('3 次')
    expect(drawer).toHaveTextContent('参数定义')
    expect(drawer).toHaveTextContent('method')
    expect(drawer).toHaveTextContent('HTTP 方法，如 GET / POST')
    expect(drawer).toHaveTextContent('url')
    expect(drawer).toHaveTextContent('必填')
    expect(drawer).toHaveTextContent('核心内置工具始终启用')
    expect(drawer).not.toHaveTextContent('{"type":"object"')

    const prompt = within(drawer).getByLabelText('调用提示词')
    fireEvent.change(prompt, { target: { value: '必须校验授权范围' } })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存配置' }))
    await waitFor(() =>
      expect(api.updateBuiltinTool).toHaveBeenCalledWith('ws-1', 'replay_http', {
        is_enabled: true,
        custom_prompt: '必须校验授权范围',
      }),
    )
    expect(toastMock.toast.success).toHaveBeenCalledWith(
      '内置工具「HTTP 流量重放」配置已保存',
    )
  })

  it('非核心工具支持启停开关与一键恢复默认', async () => {
    renderPage()
    await screen.findByText('共 3 个内置工具')
    fireEvent.click(screen.getByRole('button', { name: '查看内置工具 经验记忆检索' }))
    const drawer = await screen.findByRole('dialog', { name: '经验记忆检索' })
    expect(drawer).toHaveTextContent('该工具无需输入参数')
    const toggle = within(drawer).getByRole('switch', {
      name: '启用内置工具 经验记忆检索',
    })
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(within(drawer).getByRole('button', { name: '恢复默认' }))
    await waitFor(() => expect(api.resetBuiltinTool).toHaveBeenCalledWith('ws-1', 'memory_search'))
    expect(toastMock.toast.success).toHaveBeenCalledWith(
      '内置工具「经验记忆检索」已恢复默认配置',
    )
  })

  it('SECURITY_AUDITOR 可查看详情但不可修改配置', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    await screen.findByText('共 3 个内置工具')
    fireEvent.click(screen.getByRole('button', { name: '查看内置工具 资产库检索' }))
    const drawer = await screen.findByRole('dialog', { name: '资产库检索' })
    expect(within(drawer).queryByRole('button', { name: '保存配置' })).not.toBeInTheDocument()
    expect(within(drawer).queryByRole('button', { name: '恢复默认' })).not.toBeInTheDocument()
    expect(drawer).toHaveTextContent('仅工作空间所有者可调整内置工具')
  })
})
