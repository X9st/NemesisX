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
const settingsApi = vi.hoisted(() => ({
  listSecrets: vi.fn(),
}))
const toastMock = vi.hoisted(() => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

vi.mock('@/api/extensions', () => api)
vi.mock('@/api/settings', () => settingsApi)
vi.mock('@/stores/toastStore', () => toastMock)

import type { CustomToolOut, McpServerOut, SecretOut } from '@/api/types'
import { ToolsPage } from '@/features/tools/ToolsPage'
import { setAuthRole } from '@/test/fixtures'

const server: McpServerOut = {
  id: 'mcp-1',
  workspace_id: 'ws-1',
  name: 'asset-server',
  description: '资产测绘工具集',
  transport: 'streamable_http',
  endpoint_url: 'https://mcp.example.test/mcp',
  secret_id: 'sec-1',
  is_enabled: true,
  cached_tools: [
    {
      name: 'search_assets',
      description: '只读资产查询',
      inputSchema: { type: 'object' },
      annotations: { readOnlyHint: true },
    },
    {
      name: 'dispatch_scan',
      description: '发起主动扫描',
      inputSchema: { type: 'object' },
      annotations: {},
    },
  ],
  last_synced_at: '2026-01-01T00:00:00Z',
  status: 'CONNECTED',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const customTool: CustomToolOut = {
  id: 'tool-1',
  workspace_id: 'ws-1',
  name: 'nuclei_scan',
  description: '沙箱内运行 nuclei 模板扫描',
  parameters_schema: {
    type: 'object',
    properties: { target: { type: 'string' }, severity: { type: 'string' } },
    required: ['target'],
  },
  command_template: 'nuclei -u {{target}} -severity {{severity}}',
  requires_active_mode: true,
  is_enabled: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const secret: SecretOut = {
  id: 'sec-1',
  name: 'MCP Token',
  secret_type: 'MCP_TOKEN',
  metadata: {},
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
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
  api.listBuiltinTools.mockResolvedValue([])
  api.listMcpServers.mockResolvedValue([server])
  api.syncMcpServer.mockResolvedValue(server)
  api.updateMcpServer.mockResolvedValue({ ...server, is_enabled: false })
  api.deleteMcpServer.mockResolvedValue(undefined)
  api.createMcpServer.mockResolvedValue({ ...server, id: 'mcp-2', name: '新建服务' })
  api.listCustomTools.mockResolvedValue([customTool])
  api.createCustomTool.mockResolvedValue({ ...customTool, id: 'tool-2' })
  api.updateCustomTool.mockResolvedValue({ ...customTool, is_enabled: false })
  api.deleteCustomTool.mockResolvedValue(undefined)
  settingsApi.listSecrets.mockResolvedValue([secret])
})

describe('ToolsPage 工具与 MCP', () => {
  it('MCP 卡片展示状态与工具数，展开可查看工具清单并支持同步/测活', async () => {
    renderPage()
    fireEvent.click(screen.getByRole('tab', { name: /MCP 服务/ }))
    await screen.findByText('asset-server')
    expect(screen.getByText('连接正常')).toBeInTheDocument()
    const expand = screen.getByRole('button', { name: /已同步 2 个工具/ })
    expect(expand).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(expand)
    expect(expand).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('search_assets')).toBeInTheDocument()
    expect(screen.getByText('只读可用')).toBeInTheDocument()
    expect(screen.getByText('仅主动验证模式')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /同步 \/ 测活/ }))
    await waitFor(() => expect(api.syncMcpServer).toHaveBeenCalledWith('ws-1', 'mcp-1'))
    expect(toastMock.toast.success).toHaveBeenCalledWith(
      '「asset-server」连接正常，已同步 2 个工具',
    )
  })

  it('新建 MCP 服务抽屉直接输入 Token 自动提交加密凭证', async () => {
    renderPage()
    fireEvent.click(screen.getByRole('tab', { name: /MCP 服务/ }))
    await screen.findByText('asset-server')
    fireEvent.click(screen.getAllByRole('button', { name: '新建 MCP 服务' })[0])
    const drawer = await screen.findByRole('dialog', { name: '新建 MCP 服务' })
    fireEvent.change(within(drawer).getByLabelText('服务名称'), {
      target: { value: '新建服务' },
    })
    fireEvent.change(within(drawer).getByLabelText('Endpoint URL'), {
      target: { value: 'https://mcp.example.test/sse' },
    })
    fireEvent.change(within(drawer).getByLabelText('传输协议'), {
      target: { value: 'sse' },
    })
    fireEvent.change(within(drawer).getByLabelText('Token'), {
      target: { value: 'secret-token' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '创建服务' }))
    await waitFor(() =>
      expect(api.createMcpServer).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          name: '新建服务',
          transport: 'sse',
          endpoint_url: 'https://mcp.example.test/sse',
          api_key: 'secret-token',
        }),
      ),
    )
  })

  it('切换自定义工具 Tab，展示工具卡片并通过抽屉创建', async () => {
    renderPage()
    fireEvent.click(screen.getByRole('tab', { name: /自定义工具/ }))
    await screen.findByText('nuclei_scan')
    expect(screen.getByText('沙箱内运行 nuclei 模板扫描')).toBeInTheDocument()
    expect(screen.getByText('nuclei -u {{target}} -severity {{severity}}')).toBeInTheDocument()
    expect(screen.getByText(/参数：target, severity/)).toBeInTheDocument()

    fireEvent.click(screen.getAllByRole('button', { name: '新建自定义工具' })[0])
    const drawer = await screen.findByRole('dialog', { name: '新建自定义工具' })
    fireEvent.change(within(drawer).getByLabelText('工具名称'), {
      target: { value: 'ffuf_fuzz' },
    })
    fireEvent.change(within(drawer).getByLabelText('描述'), {
      target: { value: '目录枚举' },
    })
    fireEvent.change(within(drawer).getByLabelText('命令模板'), {
      target: { value: 'ffuf -u {{target}} -w /wordlist' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '创建工具' }))
    await waitFor(() =>
      expect(api.createCustomTool).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          name: 'ffuf_fuzz',
          description: '目录枚举',
          command_template: 'ffuf -u {{target}} -w /wordlist',
          requires_active_mode: true,
        }),
      ),
    )
  })

  it('SECURITY_AUDITOR 只读：隐藏新建/编辑/删除与同步按钮权限', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderPage()
    fireEvent.click(screen.getByRole('tab', { name: /MCP 服务/ }))
    await screen.findByText('asset-server')
    expect(screen.queryByRole('button', { name: '新建 MCP 服务' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '编辑 MCP 服务 asset-server' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /同步 \/ 测活/ })).toBeDisabled()
    expect(screen.getByText(/仅具有只读权限/)).toBeInTheDocument()
  })
})
