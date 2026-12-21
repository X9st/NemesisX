import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Terminal, Trash2 } from 'lucide-react'

import { deleteCustomTool, listCustomTools, updateCustomTool } from '@/api/extensions'
import type { CustomToolOut } from '@/api/types'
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
import { CustomToolDrawer } from '@/features/tools/CustomToolDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { toast } from '@/stores/toastStore'

interface CustomToolsTabProps {
  workspaceId: string
}

function parameterNames(schema: Record<string, unknown>): string[] {
  const properties = schema.properties
  if (typeof properties !== 'object' || properties === null || Array.isArray(properties)) {
    return []
  }
  return Object.keys(properties as Record<string, unknown>)
}

export function CustomToolsTab({ workspaceId }: CustomToolsTabProps) {
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canManage = can('extension:manage')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<CustomToolOut | null>(null)
  const [togglingId, setTogglingId] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<CustomToolOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)

  const toolsQuery = useQuery({
    queryKey: ['custom-tools', workspaceId],
    queryFn: () => listCustomTools(workspaceId),
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['custom-tools', workspaceId] })
  }

  const onToggle = async (tool: CustomToolOut, next: boolean): Promise<void> => {
    setTogglingId(tool.id)
    setPageError(null)
    try {
      await updateCustomTool(workspaceId, tool.id, { is_enabled: next })
      await refresh()
      toast.success(next ? `已启用自定义工具「${tool.name}」` : `已停用自定义工具「${tool.name}」`)
    } catch (err) {
      setPageError(errorMessage(err, '更新自定义工具状态失败'))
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
      await deleteCustomTool(workspaceId, deleteTarget.id)
      await refresh()
      toast.success(`已删除自定义工具「${deleteTarget.name}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除自定义工具失败'))
    } finally {
      setDeleting(false)
    }
  }

  const tools = toolsQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <SectionToolbar
        title="自定义工具"
        description="定义在隔离沙箱内执行的命令行工具。命令模板按 argv 渲染并下发给 nemesis-node 沙箱，出站流量强制经过安全护栏网关；标记「仅主动验证模式可用」的工具在 READ_ONLY 任务中会被自动屏蔽。"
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
              新建自定义工具
            </Button>
          ) : null
        }
      />

      {pageError ? <Notice tone="danger">{pageError}</Notice> : null}
      {!canManage ? (
        <Notice tone="warn">当前角色对自定义工具仅具有只读权限，无法新建或修改。</Notice>
      ) : null}

      {toolsQuery.isPending ? <CenteredSpinner label="正在加载自定义工具…" /> : null}
      {toolsQuery.isError ? (
        <Notice tone="danger">自定义工具加载失败：{errorMessage(toolsQuery.error)}</Notice>
      ) : null}
      {toolsQuery.isSuccess && tools.length === 0 ? (
        <EmptyState
          icon={<Terminal className="size-[18px]" aria-hidden="true" />}
          title="还没有自定义工具"
          description="定义 nuclei、ffuf 或自定义脚本的命令模板与参数 Schema，封装为可在任务中挂载的沙箱工具。"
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
                新建自定义工具
              </Button>
            ) : null
          }
        />
      ) : null}

      {tools.length > 0 ? (
        <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
          {tools.map((tool) => {
            const params = parameterNames(tool.parameters_schema ?? {})
            return (
              <li key={tool.id} className="flex flex-wrap items-start gap-3 px-4 py-3.5">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-ink">{tool.name}</span>
                    <Badge tone={tool.requires_active_mode ? 'warn' : 'ok'}>
                      {tool.requires_active_mode ? '仅主动验证模式' : '只读可用'}
                    </Badge>
                    {!tool.is_enabled ? <Badge tone="neutral">已停用</Badge> : null}
                  </div>
                  <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">
                    {tool.description || '未填写描述'}
                  </p>
                  <p className="mt-2 overflow-hidden rounded-md border border-line bg-canvas px-2.5 py-1.5 font-mono text-[13px] break-all text-ink-muted">
                    {tool.command_template}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-subtle">
                    <span>参数：{params.length > 0 ? params.join(', ') : '无'}</span>
                    <span>·</span>
                    <span className="font-mono">
                      <ShortId id={tool.id} label="工具 ID" />
                    </span>
                    <span>· 更新于 {formatDateTime(tool.updated_at)}</span>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <Switch
                    checked={tool.is_enabled}
                    onChange={(next) => void onToggle(tool, next)}
                    label={
                      tool.is_enabled
                        ? `停用自定义工具 ${tool.name}`
                        : `启用自定义工具 ${tool.name}`
                    }
                    disabled={!canManage || togglingId === tool.id}
                  />
                  {canManage ? (
                    <>
                      <IconButton
                        icon={Pencil}
                        label={`编辑自定义工具 ${tool.name}`}
                        onClick={() => {
                          setEditTarget(tool)
                          setDrawerOpen(true)
                        }}
                      />
                      <IconButton
                        icon={Trash2}
                        tone="danger"
                        label={`删除自定义工具 ${tool.name}`}
                        onClick={() => {
                          setDeleteError(null)
                          setDeleteTarget(tool)
                        }}
                      />
                    </>
                  ) : null}
                </div>
              </li>
            )
          })}
        </ul>
      ) : null}

      <CustomToolDrawer
        open={drawerOpen}
        workspaceId={workspaceId}
        tool={editTarget}
        onClose={() => {
          setDrawerOpen(false)
          setEditTarget(null)
        }}
      />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="删除自定义工具"
        description={
          <>
            确定删除自定义工具「
            <span className="font-medium text-ink">{deleteTarget?.name}</span>
            」吗？新任务将无法再挂载该工具。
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
