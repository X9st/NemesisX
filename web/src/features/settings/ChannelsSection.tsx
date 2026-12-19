import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, Pencil, Plus, Send, Trash2 } from 'lucide-react'

import { deleteChannel, listChannels, testChannel, updateChannel } from '@/api/settings'
import type { NotificationChannelOut, NotificationTestResult } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { SectionToolbar } from '@/components/ui/SectionToolbar'
import { ShortId } from '@/components/ui/ShortId'
import { Spinner } from '@/components/ui/Spinner'
import { ChannelDrawer, NOTIFY_EVENT_OPTIONS } from '@/features/settings/ChannelDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { channelTypeLabel, deliveryProviderLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

const EVENT_LABEL = new Map<string, string>(
  NOTIFY_EVENT_OPTIONS.map((item) => [item.value, item.label.split('（')[0] ?? item.label]),
)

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

function describeRules(channel: NotificationChannelOut): string {
  const rules = channel.rules ?? []
  if (rules.length === 0) {
    return '未配置通知规则（不会自动推送）'
  }
  return rules
    .map((rule, index) => {
      const eventTypes = rule.event_types ?? []
      const events =
        eventTypes.length > 0
          ? eventTypes.map((item) => EVENT_LABEL.get(item) ?? item).join('、')
          : '全部事件'
      const severity = rule.min_severity ? `≥${rule.min_severity}` : '任意级别'
      return `规则${index + 1}：${events}（${severity}）`
    })
    .join('；')
}

export function ChannelsSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canUpdate = can('workspace:update')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<NotificationChannelOut | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [results, setResults] = useState<Record<string, NotificationTestResult>>({})
  const [deleteTarget, setDeleteTarget] = useState<NotificationChannelOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const channelsQuery = useQuery({
    queryKey: ['notification-channels', workspaceId],
    queryFn: () => listChannels(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['notification-channels', workspaceId] })
  }

  const openCreate = (): void => {
    setEditTarget(null)
    setDrawerOpen(true)
  }

  const openEdit = (channel: NotificationChannelOut): void => {
    setEditTarget(channel)
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    setEditTarget(null)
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

  const onConfirmDelete = async (): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteChannel(deleteTarget.id)
      await refresh()
      toast.success(`已删除渠道「${deleteTarget.name}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除渠道失败'))
    } finally {
      setDeleting(false)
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
            onClick={openCreate}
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
                  <span className="min-w-0 flex-1 truncate font-mono text-[13px] text-ink-subtle">
                    {describeConfig(channel)}
                  </span>
                  {canUpdate ? (
                    <div className="flex flex-wrap items-center gap-1">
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
                        icon={<Pencil className="size-3" aria-hidden="true" />}
                        onClick={() => openEdit(channel)}
                        aria-label={`编辑通知渠道 ${channel.name}`}
                      >
                        编辑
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
                        variant="danger"
                        icon={<Trash2 className="size-3" aria-hidden="true" />}
                        onClick={() => {
                          setDeleteError(null)
                          setDeleteTarget(channel)
                        }}
                        aria-label={`删除通知渠道 ${channel.name}`}
                      >
                        删除
                      </Button>
                    </div>
                  ) : null}
                </div>

                <p className="text-[13px] text-ink-muted">通知规则：{describeRules(channel)}</p>

                <p className="flex flex-wrap items-center gap-x-1.5 font-mono text-[12px] text-ink-subtle">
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
                      <span key={index} className="font-mono text-[13px] text-ink-muted">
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

      {workspaceId ? (
        <ChannelDrawer
          open={drawerOpen}
          workspaceId={workspaceId}
          channel={editTarget}
          onClose={closeDrawer}
        />
      ) : null}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="删除通知渠道"
        description={
          <>
            确定删除通知渠道「
            <span className="font-medium text-ink">{deleteTarget?.name}</span>
            」吗？删除后关联的通知规则将不再向该渠道推送事件，渠道密钥不会被删除。
          </>
        }
        confirmLabel="确认删除"
        loading={deleting}
        error={deleteError}
        onConfirm={() => void onConfirmDelete()}
        onClose={() => {
          if (!deleting) {
            setDeleteTarget(null)
            setDeleteError(null)
          }
        }}
      />
    </div>
  )
}
