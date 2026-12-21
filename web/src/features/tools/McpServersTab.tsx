import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Pencil, Plug, Plus, RefreshCw, Trash2 } from 'lucide-react'

import {
  deleteMcpServer,
  listMcpServers,
  syncMcpServer,
  updateMcpServer,
} from '@/api/extensions'
import type { McpServerOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { IconButton } from '@/components/ui/IconButton'
import { Notice } from '@/components/ui/Notice'
import { SectionToolbar } from '@/components/ui/SectionToolbar'
import { ShortId } from '@/components/ui/ShortId'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { Switch } from '@/components/ui/Switch'
import { McpServerDrawer } from '@/features/tools/McpServerDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'
import { formatDateTime, formatRelativeTime } from '@/lib/format'
import { mcpStatusLabel, mcpStatusTone, mcpTransportLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

interface McpServersTabProps {
  workspaceId: string
}

export function McpServersTab({ workspaceId }: McpServersTabProps) {
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canManage = can('extension:manage')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<McpServerOut | null>(null)
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [syncingId, setSyncingId] = useState<string | null>(null)
  const [syncErrors, setSyncErrors] = useState<Record<string, string>>({})
  const [togglingId, setTogglingId] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<McpServerOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)

  const serversQuery = useQuery({
    queryKey: ['mcp-servers', workspaceId],
    queryFn: () => listMcpServers(workspaceId),
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['mcp-servers', workspaceId] })
  }

  const toggleExpanded = (id: string): void => {
    setExpanded((current) => ({ ...current, [id]: !current[id] }))
  }

  const onSync = async (server: McpServerOut): Promise<void> => {
    setSyncingId(server.id)
    setPageError(null)
    setSyncErrors((current) => {
      const next = { ...current }
      delete next[server.id]
      return next
    })
    try {
      const result = await syncMcpServer(workspaceId, server.id)
      await refresh()
      if (result.cached_tools.length > 0) {
        setExpanded((current) => ({ ...current, [server.id]: true }))
      }
      toast.success(`「${server.name}」连接正常，已同步 ${result.cached_tools.length} 个工具`)
    } catch (err) {
      setSyncErrors((current) => ({
        ...current,
        [server.id]: errorMessage(err, '连接测试或工具同步失败'),
      }))
      await refresh()
    } finally {
      setSyncingId(null)
    }
  }

  const onToggle = async (server: McpServerOut, next: boolean): Promise<void> => {
    setTogglingId(server.id)
    setPageError(null)
    try {
      await updateMcpServer(workspaceId, server.id, { is_enabled: next })
      await refresh()
      toast.success(next ? `已启用 MCP 服务「${server.name}」` : `已停用 MCP 服务「${server.name}」`)
    } catch (err) {
      setPageError(errorMessage(err, '更新 MCP 服务状态失败'))
    } finally {
      setTogglingId(null)
    }
  }

  const onConfirmDelete = async (): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteMcpServer(workspaceId, deleteTarget.id)
      await refresh()
      toast.success(`已删除 MCP 服务「${deleteTarget.name}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除 MCP 服务失败'))
    } finally {
      setDeleting(false)
    }
  }

  const servers = serversQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <SectionToolbar
        title="MCP 服务"
        description="接入外部 MCP 工具服务并缓存工具清单；任务启动时会把已启用（或已勾选）的工具动态注册进 Agent 工具集，调用结果与耗时记录为检查点。"
        action={
          canManage ? (
            <Button
              variant="primary"
              icon={<Plus className="size-3.5" aria-hidden="true" />}
              onClick={() => {
                setEditTarget(null)
                setDrawerOpen(true)
              }}
            >
              新建 MCP 服务
            </Button>
          ) : null
        }
      />

      {pageError ? <Notice tone="danger">{pageError}</Notice> : null}
      {!canManage ? (
        <Notice tone="warn">当前角色对 MCP 服务仅具有只读权限，无法新建、同步或修改。</Notice>
      ) : null}

      {serversQuery.isPending ? <CenteredSpinner label="正在加载 MCP 服务…" /> : null}
      {serversQuery.isError ? (
        <Notice tone="danger">MCP 服务加载失败：{errorMessage(serversQuery.error)}</Notice>
      ) : null}
      {serversQuery.isSuccess && servers.length === 0 ? (
        <EmptyState
          icon={<Plug className="size-[18px]" aria-hidden="true" />}
          title="还没有接入 MCP 服务"
          description="添加外部 MCP Server 的 Endpoint 与凭证，同步后即可在新建渗透任务中挂载其工具。"
          action={
            canManage ? (
              <Button
                size="sm"
                variant="primary"
                onClick={() => {
                  setEditTarget(null)
                  setDrawerOpen(true)
                }}
              >
                新建 MCP 服务
              </Button>
            ) : null
          }
        />
      ) : null}

      {servers.length > 0 ? (
        <ul className="flex flex-col gap-3">
          {servers.map((server) => {
            const isOpen = Boolean(expanded[server.id])
            const tools = server.cached_tools ?? []
            return (
              <li
                key={server.id}
                className="flex flex-col gap-3 rounded-lg border border-line bg-panel px-4 py-3.5"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        aria-hidden="true"
                        className={`size-2 shrink-0 rounded-full ${
                          server.status === 'CONNECTED'
                            ? 'bg-ok'
                            : server.status === 'ERROR'
                              ? 'bg-danger'
                              : 'bg-ink-subtle'
                        }`}
                      />
                      <h3 className="text-sm font-semibold text-ink">{server.name}</h3>
                      <Badge tone="neutral" mono>
                        {mcpTransportLabel(server.transport)}
                      </Badge>
                      <Badge tone={mcpStatusTone(server.status)}>
                        {mcpStatusLabel(server.status)}
                      </Badge>
                      {!server.is_enabled ? <Badge tone="neutral">已停用</Badge> : null}
                    </div>
                    <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">
                      {server.description || '未填写描述'}
                    </p>
                    <p className="mt-1.5 truncate font-mono text-[13px] text-ink-subtle">
                      {server.endpoint_url}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="secondary"
                      loading={syncingId === server.id}
                      disabled={!canManage}
                      icon={<RefreshCw className="size-3.5" aria-hidden="true" />}
                      onClick={() => void onSync(server)}
                    >
                      同步 / 测活
                    </Button>
                    <Switch
                      checked={server.is_enabled}
                      onChange={(next) => void onToggle(server, next)}
                      label={
                        server.is_enabled
                          ? `停用 MCP 服务 ${server.name}`
                          : `启用 MCP 服务 ${server.name}`
                      }
                      disabled={!canManage || togglingId === server.id}
                    />
                    {canManage ? (
                      <>
                        <IconButton
                          icon={Pencil}
                          label={`编辑 MCP 服务 ${server.name}`}
                          onClick={() => {
                            setEditTarget(server)
                            setDrawerOpen(true)
                          }}
                        />
                        <IconButton
                          icon={Trash2}
                          tone="danger"
                          label={`删除 MCP 服务 ${server.name}`}
                          onClick={() => {
                            setDeleteError(null)
                            setDeleteTarget(server)
                          }}
                        />
                      </>
                    ) : null}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[13px] text-ink-subtle">
                  <button
                    type="button"
                    aria-expanded={isOpen}
                    onClick={() => toggleExpanded(server.id)}
                    className="inline-flex items-center gap-1 rounded-md border border-line bg-canvas px-2 py-1 text-[13px] font-medium text-ink-muted transition-colors hover:border-line-strong hover:text-ink"
                  >
                    {isOpen ? (
                      <ChevronDown className="size-3.5" aria-hidden="true" />
                    ) : (
                      <ChevronRight className="size-3.5" aria-hidden="true" />
                    )}
                    已同步 {tools.length} 个工具
                  </button>
                  <span>
                    最近同步：
                    {server.last_synced_at
                      ? `${formatRelativeTime(server.last_synced_at)}（${formatDateTime(server.last_synced_at)}）`
                      : '尚未同步'}
                  </span>
                  <span className="inline-flex items-center gap-1 font-mono text-[12px]">
                    凭证：{server.secret_id ? <ShortId id={server.secret_id} label="凭证 ID" /> : '未绑定'}
                  </span>
                </div>

                {syncErrors[server.id] ? (
                  <Notice tone="danger">{syncErrors[server.id]}</Notice>
                ) : null}

                {isOpen ? (
                  <div className="rounded-md border border-line bg-canvas/60">
                    {tools.length === 0 ? (
                      <p className="px-3 py-3 text-[13px] text-ink-subtle">
                        尚未同步到任何工具，点击右上角「同步 / 测活」拉取工具列表。
                      </p>
                    ) : (
                      <ul className="divide-y divide-line">
                        {tools.map((tool) => {
                          const annotations = tool.annotations ?? {}
                          const readOnly = annotations.readOnlyHint === true
                          return (
                            <li key={tool.name} className="flex flex-wrap items-start gap-2 px-3 py-2.5">
                              <div className="min-w-0 flex-1">
                                <p className="font-mono text-[13px] font-semibold text-ink">
                                  {tool.name}
                                </p>
                                <p className="mt-0.5 text-[13px] leading-relaxed text-ink-muted">
                                  {tool.description || '无描述'}
                                </p>
                              </div>
                              <Badge tone={readOnly ? 'ok' : 'warn'}>
                                {readOnly ? '只读可用' : '仅主动验证模式'}
                              </Badge>
                            </li>
                          )
                        })}
                      </ul>
                    )}
                  </div>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : null}

      <McpServerDrawer
        open={drawerOpen}
        workspaceId={workspaceId}
        server={editTarget}
        onClose={() => {
          setDrawerOpen(false)
          setEditTarget(null)
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="删除 MCP 服务"
        description={
          <>
            确定删除 MCP 服务「
            <span className="font-medium text-ink">{deleteTarget?.name}</span>
            」吗？新任务将无法再挂载该服务，关联凭证不会被删除。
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
