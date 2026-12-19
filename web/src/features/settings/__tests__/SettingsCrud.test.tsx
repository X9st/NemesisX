import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const workspacesApi = vi.hoisted(() => ({
  createWorkspace: vi.fn(),
  updateWorkspace: vi.fn(),
  deleteWorkspace: vi.fn(),
  listMembers: vi.fn(),
  addMember: vi.fn(),
  updateMember: vi.fn(),
  removeMember: vi.fn(),
}))

const settingsApi = vi.hoisted(() => ({
  listSecrets: vi.fn(),
  createSecret: vi.fn(),
  updateSecret: vi.fn(),
  deleteSecret: vi.fn(),
  revealSecret: vi.fn(),
  listLlmEndpoints: vi.fn(),
  createLlmEndpoint: vi.fn(),
  updateLlmEndpoint: vi.fn(),
  deleteLlmEndpoint: vi.fn(),
  testLlmEndpoint: vi.fn(),
  testLlmEndpointDraft: vi.fn(),
  listChannels: vi.fn(),
  createChannel: vi.fn(),
  updateChannel: vi.fn(),
  deleteChannel: vi.fn(),
  testChannel: vi.fn(),
}))

vi.mock('@/api/workspaces', () => workspacesApi)
vi.mock('@/api/settings', () => settingsApi)

import { ApiError } from '@/api/http'
import type {
  LlmEndpointOut,
  MemberOut,
  NotificationChannelOut,
  SecretOut,
} from '@/api/types'
import { MembersSection } from '@/features/settings/MembersSection'
import { SecretsSection } from '@/features/settings/SecretsSection'
import { LlmEndpointsSection } from '@/features/settings/LlmEndpointsSection'
import { ChannelsSection } from '@/features/settings/ChannelsSection'
import { WorkspaceSection } from '@/features/settings/WorkspaceSection'
import { useAuthStore } from '@/stores/authStore'
import { makeWorkspace, setAuthRole } from '@/test/fixtures'

function renderWithQuery(node: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(<QueryClientProvider client={queryClient}>{node}</QueryClientProvider>)
}

const member: MemberOut = {
  user_id: 'u-2',
  email: 'zhangsan@example.com',
  display_name: '张三',
  role: 'REDTEAM_OPERATOR',
  created_at: '2025-01-01T00:00:00Z',
}

const secret: SecretOut = {
  id: 'sec-1',
  name: '旧凭证',
  secret_type: 'LLM_KEY',
  metadata: {},
  created_at: '2025-01-01T00:00:00Z',
  updated_at: '2025-01-01T00:00:00Z',
}

const endpoint: LlmEndpointOut = {
  id: 'ep-1',
  workspace_id: 'ws-1',
  name: '主模型',
  provider: 'OPENAI_COMPAT',
  tier: 'TIER_2_WORKHORSE',
  base_url: 'https://llm.example.com/v1',
  model_name: 'deepseek-flash',
  secret_vault_id: null,
  weight: 100,
  health_status: 'HEALTHY',
  cooldown_until: null,
  created_at: '2025-01-01T00:00:00Z',
}

const channel: NotificationChannelOut = {
  id: 'ch-1',
  workspace_id: 'ws-1',
  name: '飞书告警群',
  channel_type: 'FEISHU',
  config_json: { webhook_url: 'https://open.feishu.cn/open-apis/bot/v2/hook/abc' },
  secret_vault_id: null,
  is_enabled: true,
  rules: [{ event_types: ['finding.discovered'], min_severity: 'HIGH' }],
  created_at: '2025-01-01T00:00:00Z',
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  workspacesApi.listMembers.mockResolvedValue([member])
  workspacesApi.updateMember.mockResolvedValue({ ...member, role: 'SECURITY_AUDITOR' })
  workspacesApi.removeMember.mockResolvedValue(undefined)
  workspacesApi.deleteWorkspace.mockResolvedValue(undefined)
  settingsApi.listSecrets.mockResolvedValue([secret])
  settingsApi.revealSecret.mockResolvedValue({
    id: 'sec-1',
    name: '旧凭证',
    secret_type: 'LLM_KEY',
    payload: { api_key: 'old' },
  })
  settingsApi.updateSecret.mockResolvedValue({ ...secret, name: '新凭证' })
  settingsApi.deleteSecret.mockResolvedValue(undefined)
  settingsApi.listLlmEndpoints.mockResolvedValue([endpoint])
  settingsApi.updateLlmEndpoint.mockResolvedValue({ ...endpoint, health_status: 'DISABLED' })
  settingsApi.deleteLlmEndpoint.mockResolvedValue(undefined)
  settingsApi.listChannels.mockResolvedValue([channel])
  settingsApi.updateChannel.mockResolvedValue({ ...channel, is_enabled: false })
  settingsApi.deleteChannel.mockResolvedValue(undefined)
})

describe('WorkspaceSection 删除工作空间', () => {
  it('非当前工作空间需输入名称确认后删除', async () => {
    useAuthStore.setState({
      workspaces: [
        makeWorkspace({ id: 'ws-1', name: '主空间', role: 'WORKSPACE_OWNER' }),
        makeWorkspace({ id: 'ws-2', name: '备份空间', role: 'WORKSPACE_OWNER' }),
      ],
      currentWorkspaceId: 'ws-1',
    })
    renderWithQuery(<WorkspaceSection />)

    expect(screen.queryByRole('button', { name: '删除工作空间 主空间' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '删除工作空间 备份空间' }))
    const dialog = await screen.findByRole('dialog', { name: '删除工作空间' })
    expect(dialog).toHaveTextContent('备份空间')
    const confirm = within(dialog).getByRole('button', { name: '确认删除' })
    expect(confirm).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText(/请输入工作空间名称/), {
      target: { value: '备份空间' },
    })
    expect(confirm).toBeEnabled()
    fireEvent.click(confirm)
    await waitFor(() => expect(workspacesApi.deleteWorkspace).toHaveBeenCalledWith('ws-2', '备份空间'))
    await waitFor(() =>
      expect(useAuthStore.getState().workspaces.map((item) => item.id)).toEqual(['ws-1']),
    )
  })

  it('审计员看不到删除工作空间按钮', () => {
    setAuthRole('SECURITY_AUDITOR')
    useAuthStore.setState({
      workspaces: [
        makeWorkspace({ id: 'ws-1', name: '主空间', role: 'SECURITY_AUDITOR' }),
        makeWorkspace({ id: 'ws-2', name: '备份空间', role: 'SECURITY_AUDITOR' }),
      ],
      currentWorkspaceId: 'ws-1',
    })
    renderWithQuery(<WorkspaceSection />)
    expect(screen.queryByRole('button', { name: /删除工作空间/ })).not.toBeInTheDocument()
  })
})

describe('MembersSection 编辑与移除', () => {
  it('编辑成员角色通过抽屉回填并保存', async () => {
    renderWithQuery(<MembersSection />)
    await screen.findByText('张三')
    fireEvent.click(screen.getByRole('button', { name: '编辑成员 张三' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑成员角色' })
    expect(within(drawer).getByLabelText('工作空间角色')).toHaveValue('REDTEAM_OPERATOR')
    fireEvent.change(within(drawer).getByLabelText('工作空间角色'), {
      target: { value: 'SECURITY_AUDITOR' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(workspacesApi.updateMember).toHaveBeenCalledWith('ws-1', 'u-2', {
        role: 'SECURITY_AUDITOR',
      }),
    )
  })

  it('移除成员需要二次确认并展示后端约束错误', async () => {
    workspacesApi.removeMember.mockRejectedValueOnce(
      new ApiError({ status: 409, detail: 'Cannot remove the last workspace owner' }),
    )
    renderWithQuery(<MembersSection />)
    await screen.findByText('张三')
    fireEvent.click(screen.getByRole('button', { name: '移除成员 张三' }))
    const dialog = await screen.findByRole('dialog', { name: '移除成员' })
    expect(dialog).toHaveTextContent('张三')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认移除' }))
    await waitFor(() => expect(workspacesApi.removeMember).toHaveBeenCalledWith('ws-1', 'u-2'))
    expect(await within(dialog).findByText(/last workspace owner/)).toBeInTheDocument()

    workspacesApi.removeMember.mockResolvedValueOnce(undefined)
    fireEvent.click(within(dialog).getByRole('button', { name: '确认移除' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '移除成员' })).not.toBeInTheDocument(),
    )
  })

  it('审计员看不到成员编辑/移除按钮', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderWithQuery(<MembersSection />)
    await screen.findByText('张三')
    expect(screen.queryByRole('button', { name: '编辑成员 张三' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '移除成员 张三' })).not.toBeInTheDocument()
  })
})

describe('SecretsSection 编辑与删除', () => {
  it('编辑凭证可改名并轮换密钥值', async () => {
    renderWithQuery(<SecretsSection />)
    await screen.findByText('旧凭证')
    fireEvent.click(screen.getByRole('button', { name: '编辑凭证 旧凭证' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑凭证' })
    expect(within(drawer).getByLabelText('凭证名称')).toHaveValue('旧凭证')
    expect(within(drawer).getByLabelText('凭证类型')).toBeDisabled()
    fireEvent.change(within(drawer).getByLabelText('凭证名称'), {
      target: { value: '新凭证' },
    })
    fireEvent.change(within(drawer).getByLabelText('新的 API Key（可选）'), {
      target: { value: 'sk-rotated' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(settingsApi.updateSecret).toHaveBeenCalledWith('ws-1', 'sec-1', {
        name: '新凭证',
        payload: { api_key: 'sk-rotated' },
      }),
    )
  })

  it('删除凭证被引用时在确认框内展示错误', async () => {
    settingsApi.deleteSecret.mockRejectedValueOnce(
      new ApiError({ status: 409, detail: '凭证正被模型路由端点「EP」引用' }),
    )
    renderWithQuery(<SecretsSection />)
    await screen.findByText('旧凭证')
    fireEvent.click(screen.getByRole('button', { name: '删除凭证 旧凭证' }))
    const dialog = await screen.findByRole('dialog', { name: '删除凭证' })
    expect(dialog).toHaveTextContent('旧凭证')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    expect(await within(dialog).findByText(/凭证正被模型路由端点/)).toBeInTheDocument()
  })

  it('审计员看不到凭证编辑/删除入口', async () => {
    setAuthRole('SECURITY_AUDITOR')
    renderWithQuery(<SecretsSection />)
    expect(await screen.findByText(/当前角色没有凭证管理权限/)).toBeInTheDocument()
  })
})

describe('LlmEndpointsSection 编辑与删除', () => {
  it('编辑端点可修改名称与启停状态', async () => {
    settingsApi.listSecrets.mockResolvedValue([])
    renderWithQuery(<LlmEndpointsSection />)
    await screen.findByText('主模型')
    fireEvent.click(screen.getByRole('button', { name: '编辑模型端点 主模型' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑模型端点' })
    expect(within(drawer).getByLabelText('名称')).toHaveValue('主模型')
    fireEvent.change(within(drawer).getByLabelText('名称'), { target: { value: '备用模型' } })
    fireEvent.change(within(drawer).getByLabelText('端点状态'), {
      target: { value: 'DISABLED' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(settingsApi.updateLlmEndpoint).toHaveBeenCalledWith(
        'ep-1',
        expect.objectContaining({
          name: '备用模型',
          health_status: 'DISABLED',
          base_url: 'https://llm.example.com/v1',
        }),
      ),
    )
  })

  it('删除端点需要二次确认', async () => {
    settingsApi.listSecrets.mockResolvedValue([])
    renderWithQuery(<LlmEndpointsSection />)
    await screen.findByText('主模型')
    fireEvent.click(screen.getByRole('button', { name: '删除模型端点 主模型' }))
    const dialog = await screen.findByRole('dialog', { name: '删除模型端点' })
    expect(dialog).toHaveTextContent('主模型')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(settingsApi.deleteLlmEndpoint).toHaveBeenCalledWith('ep-1'))
  })

  it('审计员看不到模型端点编辑/删除按钮', async () => {
    setAuthRole('SECURITY_AUDITOR')
    settingsApi.listSecrets.mockResolvedValue([])
    renderWithQuery(<LlmEndpointsSection />)
    await screen.findByText('主模型')
    expect(screen.queryByRole('button', { name: '编辑模型端点 主模型' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '删除模型端点 主模型' })).not.toBeInTheDocument()
  })
})

describe('ChannelsSection 编辑与删除', () => {
  it('编辑渠道回填现有配置与规则并保存', async () => {
    renderWithQuery(<ChannelsSection />)
    await screen.findByText('飞书告警群')
    fireEvent.click(screen.getByRole('button', { name: '编辑通知渠道 飞书告警群' }))
    const drawer = await screen.findByRole('dialog', { name: '编辑通知渠道' })
    expect(within(drawer).getByLabelText('渠道名称')).toHaveValue('飞书告警群')
    expect(within(drawer).getByLabelText('渠道类型')).toBeDisabled()
    fireEvent.change(within(drawer).getByLabelText('渠道名称'), {
      target: { value: '飞书告警群（升级）' },
    })
    fireEvent.click(within(drawer).getByRole('button', { name: '保存更改' }))
    await waitFor(() =>
      expect(settingsApi.updateChannel).toHaveBeenCalledWith(
        'ch-1',
        expect.objectContaining({
          name: '飞书告警群（升级）',
          rules: [{ event_types: ['finding.discovered'], min_severity: 'HIGH' }],
        }),
      ),
    )
  })

  it('停用渠道与删除确认', async () => {
    renderWithQuery(<ChannelsSection />)
    await screen.findByText('飞书告警群')
    fireEvent.click(screen.getByRole('button', { name: '停用' }))
    await waitFor(() =>
      expect(settingsApi.updateChannel).toHaveBeenCalledWith('ch-1', { is_enabled: false }),
    )
    fireEvent.click(screen.getByRole('button', { name: '删除通知渠道 飞书告警群' }))
    const dialog = await screen.findByRole('dialog', { name: '删除通知渠道' })
    expect(dialog).toHaveTextContent('飞书告警群')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
    await waitFor(() => expect(settingsApi.deleteChannel).toHaveBeenCalledWith('ch-1'))
  })
})
