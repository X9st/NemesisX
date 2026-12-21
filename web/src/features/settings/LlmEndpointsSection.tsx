import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2, Zap } from 'lucide-react'

import {
  deleteLlmEndpoint,
  listLlmEndpoints,
  listSecrets,
  testLlmEndpoint,
} from '@/api/settings'
import type { LlmEndpointOut, LlmEndpointProbeOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { SectionToolbar } from '@/components/ui/SectionToolbar'
import { ShortId } from '@/components/ui/ShortId'
import { Spinner } from '@/components/ui/Spinner'
import {
  LlmEndpointDrawer,
  ProbeResultNotice,
} from '@/features/settings/LlmEndpointDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { llmHealthLabel, llmHealthTone, llmProviderLabel, llmTierLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

export function LlmEndpointsSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canUpdate = can('workspace:update')
  const canListSecrets = can('vault:manage_secrets')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<LlmEndpointOut | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)
  const [testingId, setTestingId] = useState<string | null>(null)
  const [testResults, setTestResults] = useState<Record<string, LlmEndpointProbeOut>>({})
  const [deleteTarget, setDeleteTarget] = useState<LlmEndpointOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const endpointsQuery = useQuery({
    queryKey: ['llm-endpoints', workspaceId],
    queryFn: () => listLlmEndpoints(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const secretsQuery = useQuery({
    queryKey: ['secrets', workspaceId],
    queryFn: () => listSecrets(workspaceId ?? ''),
    enabled: Boolean(workspaceId) && canListSecrets,
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['llm-endpoints', workspaceId] })
  }

  const openCreate = (): void => {
    setEditTarget(null)
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    setEditTarget(null)
  }

  const onTestEndpoint = async (endpointId: string): Promise<void> => {
    setTestingId(endpointId)
    setPageError(null)
    try {
      const result = await testLlmEndpoint(endpointId)
      setTestResults((current) => ({ ...current, [endpointId]: result }))
    } catch (err) {
      setTestResults((current) => ({
        ...current,
        [endpointId]: {
          ok: false,
          latency_ms: 0,
          status_code: null,
          message: errorMessage(err, '测试连接失败'),
        },
      }))
    } finally {
      setTestingId(null)
    }
  }

  const onConfirmDelete = async (): Promise<void> => {
    if (!deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteLlmEndpoint(deleteTarget.id)
      await refresh()
      toast.success(`已删除模型端点「${deleteTarget.name}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除模型端点失败'))
    } finally {
      setDeleting(false)
    }
  }

  const endpoints = endpointsQuery.data ?? []
  const secrets = secretsQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <SectionToolbar
        title="模型路由"
        description="配置大模型服务商与路由层级；系统按层级、权重与健康状态自动选择模型，单个端点异常时自动切换。"
        action={
          <Button
            variant="primary"
            icon={<Plus className="size-3.5" aria-hidden="true" />}
            disabled={!canUpdate}
            title={canUpdate ? undefined : '当前角色没有工作空间配置权限'}
            onClick={openCreate}
          >
            添加模型端点
          </Button>
        }
      />

      {pageError ? <Notice tone="danger">{pageError}</Notice> : null}
      {!canUpdate ? (
        <Notice tone="warn">当前角色没有工作空间配置权限，仅可查看模型端点列表。</Notice>
      ) : null}

      {endpointsQuery.isPending ? <Spinner label="正在加载模型端点…" /> : null}
      {endpointsQuery.isError ? (
        <Notice tone="danger">模型端点加载失败：{errorMessage(endpointsQuery.error)}</Notice>
      ) : null}
      {endpointsQuery.isSuccess && endpoints.length === 0 ? (
        <EmptyState
          title="还没有配置模型端点"
          description="点击右上角「添加模型端点」，至少配置一个模型服务后 AI 才能开始推理与编排。"
        />
      ) : null}

      {endpoints.length > 0 ? (
        <ul className="divide-y divide-slate-200/70 overflow-hidden rounded-xl border border-slate-200/80 bg-white">
          {endpoints.map((endpoint) => (
            <li key={endpoint.id} className="flex flex-col gap-2 px-4 py-3">
              <div className="flex flex-wrap items-start gap-2">
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-1.5 text-xs font-medium text-slate-900">
                    {endpoint.name}
                    <Badge tone={llmHealthTone(endpoint.health_status)}>
                      {llmHealthLabel(endpoint.health_status)}
                    </Badge>
                  </p>
                  <p className="mt-1 truncate text-[13px] text-slate-700">
                    {llmProviderLabel(endpoint.provider)} · {llmTierLabel(endpoint.tier)} ·{' '}
                    <span className="font-mono">{endpoint.model_name}</span>
                  </p>
                  <p className="mt-0.5 truncate font-mono text-[13px] text-slate-600">
                    {endpoint.base_url}
                  </p>
                  <p className="mt-1 flex flex-wrap items-center gap-x-1.5 text-[12px] text-slate-600">
                    <ShortId id={endpoint.id} label="端点 ID" />
                    <span>· 权重 {endpoint.weight} · 关联凭证</span>
                    {endpoint.secret_vault_id ? (
                      <ShortId id={endpoint.secret_vault_id} label="凭证 ID" />
                    ) : (
                      <span>未绑定</span>
                    )}
                  </p>
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-1">
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={testingId === endpoint.id}
                    icon={<Zap className="size-3" aria-hidden="true" />}
                    onClick={() => void onTestEndpoint(endpoint.id)}
                  >
                    测试连接
                  </Button>
                  {canUpdate ? (
                    <>
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Pencil className="size-3" aria-hidden="true" />}
                        onClick={() => {
                          setEditTarget(endpoint)
                          setDrawerOpen(true)
                        }}
                        aria-label={`编辑模型端点 ${endpoint.name}`}
                      >
                        编辑
                      </Button>
                      <Button
                        size="sm"
                        variant="danger"
                        icon={<Trash2 className="size-3" aria-hidden="true" />}
                        onClick={() => {
                          setDeleteError(null)
                          setDeleteTarget(endpoint)
                        }}
                        aria-label={`删除模型端点 ${endpoint.name}`}
                      >
                        删除
                      </Button>
                    </>
                  ) : null}
                </div>
              </div>
              {testResults[endpoint.id] ? (
                <ProbeResultNotice result={testResults[endpoint.id] ?? null} />
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {workspaceId ? (
        <LlmEndpointDrawer
          open={drawerOpen}
          workspaceId={workspaceId}
          endpoint={editTarget}
          secrets={secrets}
          canListSecrets={canListSecrets}
          onClose={closeDrawer}
        />
      ) : null}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="删除模型端点"
        description={
          <>
            确定删除模型端点「
            <span className="font-medium text-slate-900">{deleteTarget?.name}</span>
            」吗？删除后模型路由不再向该端点分发推理请求，关联凭证不会被删除。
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
