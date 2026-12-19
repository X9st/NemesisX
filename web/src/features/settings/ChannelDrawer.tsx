import { useEffect, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Plus, Save, Trash2 } from 'lucide-react'

import { createChannel, updateChannel } from '@/api/settings'
import type {
  NotificationChannelCreate,
  NotificationChannelOut,
  NotificationChannelUpdate,
  NotificationRule,
} from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import {
  CHANNEL_TYPES,
  SEVERITIES,
  type ChannelType,
  type Severity,
} from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import { SEVERITY_LABEL } from '@/lib/findingStatus'
import { channelTypeLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

export const NOTIFY_EVENT_OPTIONS = [
  { value: 'finding.discovered', label: '发现漏洞（finding.discovered）' },
  { value: 'finding.confirmed', label: '漏洞确认（finding.confirmed）' },
  { value: 'gateway.alert', label: '安全护栏告警（gateway.alert）' },
] as const

const EMAIL_PORTS = [25, 465, 587, 2525] as const

interface RuleDraft {
  id: number
  event_types: string[]
  min_severity: Severity | null
}

let ruleSeq = 0

function newRule(eventTypes: string[] = []): RuleDraft {
  ruleSeq += 1
  return { id: ruleSeq, event_types: [...eventTypes], min_severity: null }
}

interface ChannelDrawerProps {
  open: boolean
  workspaceId: string
  channel: NotificationChannelOut | null
  onClose: () => void
  onSaved?: (channel: NotificationChannelOut) => void
}

export function ChannelDrawer({
  open,
  workspaceId,
  channel,
  onClose,
  onSaved,
}: ChannelDrawerProps) {
  const queryClient = useQueryClient()
  const editing = Boolean(channel)
  const [name, setName] = useState('')
  const [channelType, setChannelType] = useState<ChannelType>('FEISHU')
  const [webhookUrl, setWebhookUrl] = useState('')
  const [emailHost, setEmailHost] = useState('')
  const [emailPort, setEmailPort] = useState('587')
  const [emailFrom, setEmailFrom] = useState('')
  const [emailTo, setEmailTo] = useState('')
  const [rules, setRules] = useState<RuleDraft[]>([])
  const [drawerError, setDrawerError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!open) {
      return
    }
    setDrawerError(null)
    if (channel) {
      const config = channel.config_json ?? {}
      setName(channel.name)
      setChannelType(channel.channel_type)
      if (channel.channel_type === 'EMAIL') {
        setEmailHost(typeof config.host === 'string' ? config.host : '')
        setEmailPort(String(typeof config.port === 'number' ? config.port : 587))
        setEmailFrom(typeof config.from_addr === 'string' ? config.from_addr : '')
        setEmailTo(Array.isArray(config.to_addrs) ? config.to_addrs.join(', ') : '')
        setWebhookUrl('')
      } else {
        const url =
          typeof config.webhook_url === 'string'
            ? config.webhook_url
            : typeof config.url === 'string'
              ? config.url
              : ''
        setWebhookUrl(url)
        setEmailHost('')
        setEmailPort('587')
        setEmailFrom('')
        setEmailTo('')
      }
      const existingRules = channel.rules ?? []
      setRules(
        existingRules.length > 0
          ? existingRules.map((rule) => {
              ruleSeq += 1
              return {
                id: ruleSeq,
                event_types: [...(rule.event_types ?? [])],
                min_severity: rule.min_severity ?? null,
              }
            })
          : [],
      )
    } else {
      setName('')
      setChannelType('FEISHU')
      setWebhookUrl('')
      setEmailHost('')
      setEmailPort('587')
      setEmailFrom('')
      setEmailTo('')
      setRules([newRule(NOTIFY_EVENT_OPTIONS.map((item) => item.value))])
    }
  }, [open, channel])

  const close = (): void => {
    if (!pending) {
      setDrawerError(null)
      onClose()
    }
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

  const toggleRuleEvent = (ruleId: number, eventType: string): void => {
    setRules((current) =>
      current.map((rule) =>
        rule.id === ruleId
          ? {
              ...rule,
              event_types: rule.event_types.includes(eventType)
                ? rule.event_types.filter((item) => item !== eventType)
                : [...rule.event_types, eventType],
            }
          : rule,
      ),
    )
  }

  const setRuleSeverity = (ruleId: number, value: string): void => {
    setRules((current) =>
      current.map((rule) =>
        rule.id === ruleId
          ? { ...rule, min_severity: value ? (value as Severity) : null }
          : rule,
      ),
    )
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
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
    const rulePayload: NotificationRule[] = rules.map((rule) => ({
      event_types: rule.event_types,
      min_severity: rule.min_severity,
    }))
    setPending(true)
    try {
      let saved: NotificationChannelOut
      if (channel) {
        const body: NotificationChannelUpdate = {
          name: name.trim(),
          config_json: config,
          rules: rulePayload,
        }
        saved = await updateChannel(channel.id, body)
        toast.success('通知渠道已更新')
      } else {
        const body: NotificationChannelCreate = {
          name: name.trim(),
          channel_type: channelType,
          config_json: config,
          rules: rulePayload,
        }
        saved = await createChannel(workspaceId, body)
        toast.success('通知渠道已创建')
      }
      await queryClient.invalidateQueries({ queryKey: ['notification-channels', workspaceId] })
      onSaved?.(saved)
      onClose()
    } catch (err) {
      setDrawerError(errorMessage(err, channel ? '更新通知渠道失败' : '创建通知渠道失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title={editing ? '编辑通知渠道' : '新建通知渠道'}
      description={
        editing
          ? '修改渠道名称、Webhook / SMTP 配置与通知规则；留空的敏感字段会保留原值。'
          : '配置接收漏洞与安全护栏告警的渠道；Webhook 地址仅允许公网可达地址，密钥不会回显。'
      }
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="channel-form"
            loading={pending}
            icon={
              editing ? (
                <Save className="size-3.5" aria-hidden="true" />
              ) : (
                <Plus className="size-3.5" aria-hidden="true" />
              )
            }
          >
            {editing ? '保存更改' : '创建渠道'}
          </Button>
        </>
      }
    >
      <form id="channel-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field label="渠道名称" htmlFor="channel-name">
          <Input
            id="channel-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：安全告警群"
            autoFocus
          />
        </Field>
        <Field
          label="渠道类型"
          htmlFor="channel-type"
          hint={editing ? '渠道类型创建后不可变更；如需更换类型请新建渠道' : undefined}
        >
          <Select
            id="channel-type"
            value={channelType}
            disabled={editing}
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

        <div className="flex flex-col gap-2 rounded-lg border border-line bg-canvas/60 p-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <p className="text-xs font-medium text-ink">通知规则</p>
              <p className="mt-1 text-[13px] text-ink-subtle">
                命中任一规则时才会自动推送；事件类型全不选表示匹配全部事件，严重度不限表示任意级别。
              </p>
            </div>
            <Button
              size="sm"
              variant="secondary"
              type="button"
              icon={<Plus className="size-3" aria-hidden="true" />}
              onClick={() => setRules((current) => [...current, newRule()])}
            >
              添加规则
            </Button>
          </div>
          {rules.length === 0 ? (
            <p className="rounded-md border border-dashed border-line px-3 py-2 text-[13px] text-ink-subtle">
              尚未配置通知规则，当前渠道不会自动推送事件。
            </p>
          ) : (
            rules.map((rule, index) => (
              <div
                key={rule.id}
                className="flex flex-col gap-2.5 rounded-md border border-line bg-panel p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-ink">规则 {index + 1}</span>
                  <Button
                    size="sm"
                    variant="danger"
                    type="button"
                    icon={<Trash2 className="size-3" aria-hidden="true" />}
                    onClick={() =>
                      setRules((current) => current.filter((item) => item.id !== rule.id))
                    }
                    aria-label={`移除规则 ${index + 1}`}
                  >
                    移除规则
                  </Button>
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-2">
                  {NOTIFY_EVENT_OPTIONS.map((option) => (
                    <label
                      key={option.value}
                      className="inline-flex items-center gap-1.5 text-[13px] text-ink-muted"
                    >
                      <input
                        type="checkbox"
                        checked={rule.event_types.includes(option.value)}
                        onChange={() => toggleRuleEvent(rule.id, option.value)}
                        className="accent-accent"
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
                <Field
                  label="最低严重级别"
                  htmlFor={`channel-rule-severity-${rule.id}`}
                  hint="仅当事件严重度达到该级别时推送；不限表示任意级别"
                >
                  <Select
                    id={`channel-rule-severity-${rule.id}`}
                    value={rule.min_severity ?? ''}
                    onChange={(event) => setRuleSeverity(rule.id, event.target.value)}
                  >
                    <option value="">不限（任意级别）</option>
                    {SEVERITIES.map((item) => (
                      <option key={item} value={item}>
                        {SEVERITY_LABEL[item]}
                      </option>
                    ))}
                  </Select>
                </Field>
              </div>
            ))
          )}
        </div>

        {drawerError ? <Notice tone="danger">{drawerError}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
