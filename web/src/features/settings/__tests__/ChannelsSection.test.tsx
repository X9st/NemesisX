import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  listChannels: vi.fn(),
  createChannel: vi.fn(),
  updateChannel: vi.fn(),
  deleteChannel: vi.fn(),
  testChannel: vi.fn(),
}))

vi.mock('@/api/settings', () => api)

import type { NotificationChannelOut } from '@/api/types'
import { ChannelsSection } from '@/features/settings/ChannelsSection'
import { selectOption } from '@/test/select'
import { setAuthRole } from '@/test/fixtures'

const channel: NotificationChannelOut = {
  id: 'ch-1',
  workspace_id: 'ws-1',
  name: '飞书-安全告警',
  channel_type: 'FEISHU',
  config_json: { webhook_url: 'https://open.feishu.cn/open-apis/bot/v2/hook/abc' },
  secret_vault_id: null,
  is_enabled: true,
  created_at: '2025-01-01T00:00:00Z',
}

function renderSection() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <ChannelsSection />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  setAuthRole('WORKSPACE_OWNER')
  api.listChannels.mockResolvedValue([channel])
  api.createChannel.mockResolvedValue({ ...channel, id: 'ch-2', name: '飞书-新渠道' })
  api.testChannel.mockResolvedValue({
    ok: true,
    results: [{ ok: true, provider: 'FEISHU', status_code: 200 }],
  })
})

describe('ChannelsSection', () => {
  it('创建渠道提交正确的 payload', async () => {
    renderSection()
    await screen.findByText('飞书-安全告警')
    fireEvent.click(screen.getByRole('button', { name: '新建通知渠道' }))

    fireEvent.change(screen.getByLabelText('渠道名称'), { target: { value: '飞书-新渠道' } })
    selectOption(screen.getByRole('combobox', { name: '渠道类型' }), '飞书')
    fireEvent.change(screen.getByLabelText('Webhook URL'), {
      target: { value: 'https://open.feishu.cn/open-apis/bot/v2/hook/new' },
    })
    fireEvent.click(screen.getByRole('button', { name: '创建渠道' }))

    await waitFor(() =>
      expect(api.createChannel).toHaveBeenCalledWith('ws-1', {
        name: '飞书-新渠道',
        channel_type: 'FEISHU',
        config_json: { webhook_url: 'https://open.feishu.cn/open-apis/bot/v2/hook/new' },
        rules: [
          {
            event_types: ['finding.discovered', 'finding.confirmed', 'gateway.alert'],
            min_severity: null,
          },
        ],
      }),
    )
  })

  it('Webhook URL 非法时阻止提交并提示', async () => {
    renderSection()
    await screen.findByText('飞书-安全告警')
    fireEvent.click(screen.getByRole('button', { name: '新建通知渠道' }))

    fireEvent.change(screen.getByLabelText('渠道名称'), { target: { value: '坏渠道' } })
    fireEvent.change(screen.getByLabelText('Webhook URL'), {
      target: { value: 'ftp://internal.example/hook' },
    })
    fireEvent.click(screen.getByRole('button', { name: '创建渠道' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('http:// 或 https://')
    expect(api.createChannel).not.toHaveBeenCalled()
  })

  it('点击测试按钮展示投递结果', async () => {
    renderSection()
    await screen.findByText('飞书-安全告警')

    fireEvent.click(screen.getByRole('button', { name: '测试' }))

    await waitFor(() =>
      expect(api.testChannel).toHaveBeenCalledWith('ch-1', expect.objectContaining({ title: 'NemesisX 测试通知' })),
    )

    const result = await screen.findByTestId('channel-test-result')
    expect(within(result).getByText('测试成功')).toBeInTheDocument()
    expect(result).toHaveTextContent('飞书')
    expect(result).toHaveTextContent('HTTP 200')
  })

  it('邮件渠道渲染 SMTP 字段', async () => {
    renderSection()
    await screen.findByText('飞书-安全告警')
    fireEvent.click(screen.getByRole('button', { name: '新建通知渠道' }))
    selectOption(screen.getByRole('combobox', { name: '渠道类型' }), '邮件（SMTP）')
    expect(screen.getByLabelText('SMTP 主机')).toBeInTheDocument()
    expect(screen.getByLabelText(/发件人/)).toBeInTheDocument()
    expect(screen.getByLabelText(/收件人/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Webhook URL')).not.toBeInTheDocument()
  })
})
