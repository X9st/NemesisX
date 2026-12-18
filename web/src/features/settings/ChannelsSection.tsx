import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, Plus, Send, Trash } from 'lucide-react'

import {
  createChannel,
  deleteChannel,
  listChannels,
  testChannel,
  updateChannel,
} from '@/api/settings'
import type {
  NotificationChannelCreate,
  NotificationChannelOut,
  NotificationTestResult,
} from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input, Select } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SectionToolbar } from '@/components/ui/SectionToolbar'
import { ShortId } from '@/components/ui/ShortId'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Spinner } from '@/components/ui/Spinner'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { CHANNEL_TYPES, type ChannelType } from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { channelTypeLabel, deliveryProviderLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

function describeConfig(channel: NotificationChannelOut): string {
  const config = channel.config_json
  const url = typeof config.webhook_url === 'string' ? config.webhook_url : config.url
  if (typeof url === 'string') {
    return url
  }
  if (typeof config.host === 'string') {
    const to = Array.isArray(config.to_addrs) ? config.to_addrs.join(', ') : ''
    return `${config.host}:${String(config.port ?? '')} → ${to}`
  }
  return JSON.stringify(config)
}

const EMAIL_PORTS = [25, 465, 587, 2525] as const

export function ChannelsSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canUpdate = can('workspace:update')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [name, setName] = useState('')
  const [channelType, setChannelType] = useState<ChannelType>('FEISHU')
  const [webhookUrl, setWebhookUrl] = useState('')
  const [emailHost, setEmailHost] = useState('')
  const [emailPort, setEmailPort] = useState('587')
  const [emailFrom, setEmailFrom] = useState('')
  const [emailTo, setEmailTo] = useState('')
  const [drawerError, setDrawerError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const [pageError, setPageError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [results, setResults] = useState<Record<string, NotificationTestResult>>({})

  const channelsQuery = useQuery({
    queryKey: ['notification-channels', workspaceId],
    queryFn: () => listChannels(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['notification-channels', workspaceId] })
  }

  const resetDrawer = (): void => {
    setName('')
    setChannelType('FEISHU')
    setWebhookUrl('')
    setEmailHost('')
    setEmailPort('587')
    setEmailFrom('')
    setEmailTo('')
    setDrawerError(null)
  }

  const openDrawer = (): void => {
    resetDrawer()
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    resetDrawer()
  }

  const buildConfig = (): Record<string, unknown> | null => {
    if (channelType === 'EMAIL') {
      if (!emailHost.trim() || !emailFrom.trim() || !emailTo.trim()) {
        setDrawerError('邮件渠道需要填写 SMTP 主机、发件人与收件人')
        return null
      }
      const port = emailPort.trim() ? Number(emailPort) : 587
      if (!Number.isFinite(port) || !(EMAIL_PORTS as readonly number[]).includes(port)) {
        setDrawerError('SMTP 端口仅支持 25 / 465 / 587 / 2525')
        return null
      }
      const toAddrs = emailTo
        .split(/[,;\n]/)
        .map((item) => item.trim())
        .filter((item) => item.length > 0)
      if (toAddrs.length === 0) {
        setDrawerError('请至少填写一个收件人邮箱')
        return null
      }
      return { host: emailHost.trim(), port, from_addr: emailFrom.trim(), to_addrs: toAddrs }
    }
    const url = webhookUrl.trim()
    if (!url) {
      setDrawerError('请输入 Webhook URL')
      return null
    }
    if (!/^https?:\/\//i.test(url)) {
      setDrawerError('Webhook URL 需以 http:// 或 https:// 开头')
      return null
    }
    return channelType === 'WEBHOOK' ? { url } : { webhook_url: url }
  }

  const onCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    setDrawerError(null)
    if (!name.trim()) {
      setDrawerError('请输入渠道名称')
      return
    }
    const config = buildConfig()
    if (!config) {
      return
    }
    const body: NotificationChannelCreate = {
      name: name.trim(),
      channel_type: channelType,
      config_json: config,
    }
    setPending(true)
    try {
      await createChannel(workspaceId, body)
      await refresh()
      toast.success('通知渠道已创建')
      closeDrawer()
    } catch (err) {
      setDrawerError(errorMessage(err, '创建通知渠道失败'))
    } finally {
      setPending(false)
    }
  }

  const onTest = async (channel: NotificationChannelOut): Promise<void> => {
    setBusyId(channel.id)
    setPageError(null)
    try {
      const result = await testChannel(channel.id, {
        title: 'NemesisX 测试通知',
        body: '这是一条来自 NemesisX 工作台的测试消息。',
      })
      setResults((current) => ({ ...current, [channel.id]: result }))
    } catch (err) {
      setPageError(errorMessage(err, '发送测试通知失败'))
    } finally {
      setBusyId(null)
    }
  }

  const onToggle = async (channel: NotificationChannelOut): Promise<void> => {
    setBusyId(channel.id)
    setPageError(null)
    try {
      await updateChannel(channel.id, { is_enabled: !channel.is_enabled })
      await refresh()
    } catch (err) {
      setPageError(errorMessage(err, '更新渠道状态失败'))
    } finally {
      setBusyId(null)
    }
  }

  const onDelete = async (channel: NotificationChannelOut): Promise<void> => {
    setBusyId(channel.id)
    setPageError(null)
    try {
      await deleteChannel(channel.id)
      await refresh()
      toast.success(`已删除渠道 ${channel.name}`)
    } catch (err) {
      setPageError(errorMessage(err, '删除渠道失败'))
    } finally {
      setBusyId(null)
    }
  }

  const channels = channelsQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <SectionToolbar
        title="通知渠道"
        description="将漏洞发现、漏洞确认与安全护栏告警实时推送到团队协作工具或邮箱；渠道密钥加密保存且不会回显。"
        action={
          <Button
            variant="primary"
            icon={<Plus className="size-3.5" aria-hidden="true" />}
            disabled={!canUpdate}
            title={canUpdate ? undefined : '当前角色没有通知渠道管理权限'}
            onClick={openDrawer}
          >
            新建通知渠道
          </Button>
        }
      />

      {pageError ? <Notice tone="danger">{pageError}</Notice> : null}
      {!canUpdate ? (
        <Notice tone="warn">当前角色没有通知渠道管理权限，仅可查看渠道列表与测试结果。</Notice>
      ) : null}

      {channelsQuery.isPending ? <Spinner label="正在加载通知渠道…" /> : null}
      {channelsQuery.isError ? (
        <Notice tone="danger">通知渠道加载失败：{errorMessage(channelsQuery.error)}</Notice>
      ) : null}
      {channelsQuery.isSuccess && channels.length === 0 ? (
        <EmptyState
          icon={<Bell className="size-4" aria-hidden="true" />}
          title="还没有通知渠道"
          description="点击右上角「新建通知渠道」，配置飞书、钉钉、企业微信、Slack、邮件或通用 Webhook，漏洞发现与安全护栏告警会实时推送。"
        />
      ) : null}

      {channels.length > 0 ? (
        <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
          {channels.map((channel) => {
            const result = results[channel.id]
            return (
              <li key={channel.id} className="flex flex-col gap-1.5 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-ink">{channel.name}</span>
                  <Badge tone="accent">{channelTypeLabel(channel.channel_type)}</Badge>
                  <Badge tone={channel.is_enabled ? 'ok' : 'neutral'}>
                    {channel.is_enabled ? '已启用' : '已停用'}
                  </Badge>
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-ink-subtle">
                    {describeConfig(channel)}
                  </span>
                  {canUpdate ? (
                    <div className="flex items-center gap-1">
                      <Button
                        size="sm"
                        variant="ghost"
                        loading={busyId === channel.id}
                        icon={<Send className="size-3" aria-hidden="true" />}
                        onClick={() => void onTest(channel)}
                      >
                        测试
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        loading={busyId === channel.id}
                        onClick={() => void onToggle(channel)}
                      >
                        {channel.is_enabled ? '停用' : '启用'}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        loading={busyId === channel.id}
                        icon={<Trash className="size-3" aria-hidden="true" />}
                        onClick={() => void onDelete(channel)}
                      >
                        删除
                      </Button>
                    </div>
                  ) : null}
                </div>

                <p className="flex flex-wrap items-center gap-x-1.5 font-mono text-[10px] text-ink-subtle">
                  <ShortId id={channel.id} label="渠道 ID" />
                  <span>· 创建于 {formatDateTime(channel.created_at)}</span>
                </p>

                {result ? (
                  <div
                    data-testid="channel-test-result"
                    className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-canvas px-2.5 py-1.5"
                  >
                    <Badge tone={result.ok ? 'ok' : 'danger'}>
                      {result.ok ? '测试成功' : '测试失败'}
                    </Badge>
                    {(result.results ?? []).map((item, index) => (
                      <span key={index} className="font-mono text-[11px] text-ink-muted">
                        {deliveryProviderLabel(item.provider)} · {item.ok ? '成功' : '失败'}
                        {typeof item.status_code === 'number' ? ` · HTTP ${item.status_code}` : ''}
                        {item.error ? ` · ${item.error}` : ''}
                      </span>
                    ))}
                  </div>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : null}

      <SlideDrawer
        open={drawerOpen}
        title="新建通知渠道"
        description="配置接收漏洞与安全护栏告警的渠道；Webhook 地址仅允许公网可达地址，密钥不会回显。"
        onClose={closeDrawer}
        footer={
          <>
            <Button onClick={closeDrawer}>取消</Button>
            <Button
              variant="primary"
              type="submit"
              form="channel-form"
              loading={pending}
              icon={<Plus className="size-3.5" aria-hidden="true" />}
            >
              创建渠道
            </Button>
          </>
        }
      >
        <form id="channel-form" onSubmit={onCreate} className="flex flex-col gap-4" noValidate>
          <Field label="渠道名称" htmlFor="channel-name">
            <Input
              id="channel-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：安全告警群"
              autoFocus
            />
          </Field>
          <Field label="渠道类型" htmlFor="channel-type">
            <Select
              id="channel-type"
              value={channelType}
              onChange={(event) => {
                setChannelType(event.target.value as ChannelType)
                setDrawerError(null)
              }}
            >
              {CHANNEL_TYPES.map((type) => (
                <option key={type} value={type}>
                  {channelTypeLabel(type)}
                </option>
              ))}
            </Select>
          </Field>

          {channelType === 'EMAIL' ? (
            <div className="flex flex-col gap-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Field label="SMTP 主机" htmlFor="channel-email-host">
                  <Input
                    id="channel-email-host"
                    value={emailHost}
                    onChange={(event) => setEmailHost(event.target.value)}
                    placeholder="smtp.example.com"
                    className="font-mono"
                  />
                </Field>
                <Field label="SMTP 端口" htmlFor="channel-email-port" hint="25 / 465 / 587 / 2525">
                  <Input
                    id="channel-email-port"
                    type="number"
                    value={emailPort}
                    onChange={(event) => setEmailPort(event.target.value)}
                  />
                </Field>
              </div>
              <Field label="发件人邮箱" htmlFor="channel-email-from">
                <Input
                  id="channel-email-from"
                  value={emailFrom}
                  onChange={(event) => setEmailFrom(event.target.value)}
                  placeholder="nemesisx@example.com"
                />
              </Field>
              <Field label="收件人邮箱" htmlFor="channel-email-to" hint="多个收件人用逗号分隔">
                <Input
                  id="channel-email-to"
                  value={emailTo}
                  onChange={(event) => setEmailTo(event.target.value)}
                  placeholder="soc@example.com, oncall@example.com"
                />
              </Field>
            </div>
          ) : (
            <Field
              label="Webhook URL"
              htmlFor="channel-webhook-url"
              hint="仅允许公网地址；回环、内网与云元数据地址会被自动拒绝"
            >
              <Input
                id="channel-webhook-url"
                value={webhookUrl}
                onChange={(event) => setWebhookUrl(event.target.value)}
                placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                className="font-mono"
              />
            </Field>
          )}

          {drawerError ? <Notice tone="danger">{drawerError}</Notice> : null}
        </form>
      </SlideDrawer>
    </div>
  )
}
