import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash } from 'lucide-react'

import {
  createLlmEndpoint,
  deleteLlmEndpoint,
  listLlmEndpoints,
  listSecrets,
} from '@/api/settings'
import type { LlmEndpointCreate } from '@/api/types'
import { Badge, type Tone } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input, Select } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { Spinner } from '@/components/ui/Spinner'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { LLM_PROVIDERS, LLM_TIERS, type LlmProvider, type LlmTier } from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import { shortId } from '@/lib/format'
import { toast } from '@/stores/toastStore'

const HEALTH_TONE: Record<string, Tone> = {
  HEALTHY: 'ok',
  DEGRADED: 'warn',
  DISABLED: 'neutral',
}

export function LlmEndpointsSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canUpdate = can('workspace:update')
  const canListSecrets = can('vault:manage_secrets')

  const [name, setName] = useState('')
  const [provider, setProvider] = useState<LlmProvider>('OPENAI_COMPAT')
  const [tier, setTier] = useState<LlmTier>('TIER_2_WORKHORSE')
  const [baseUrl, setBaseUrl] = useState('')
  const [modelName, setModelName] = useState('')
  const [secretId, setSecretId] = useState('')
  const [weight, setWeight] = useState('100')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)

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

  const onCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    if (!name.trim() || !baseUrl.trim() || !modelName.trim()) {
      setError('名称、Base URL 与模型名称均为必填')
      return
    }
    const weightValue = weight.trim() ? Number(weight) : 100
    if (!Number.isFinite(weightValue) || weightValue < 0 || weightValue > 1000) {
      setError('权重需为 0–1000 之间的整数')
      return
    }
    const body: LlmEndpointCreate = {
      name: name.trim(),
      provider,
      tier,
      base_url: baseUrl.trim(),
      model_name: modelName.trim(),
      weight: Math.floor(weightValue),
    }
    if (secretId) {
      body.secret_vault_id = secretId
    }
    setPending(true)
    setError(null)
    try {
      await createLlmEndpoint(workspaceId, body)
      setName('')
      setBaseUrl('')
      setModelName('')
      setSecretId('')
      setWeight('100')
      await refresh()
      toast.success('LLM 端点已添加')
    } catch (err) {
      setError(errorMessage(err, '添加 LLM 端点失败'))
    } finally {
      setPending(false)
    }
  }

  const onDelete = async (endpointId: string): Promise<void> => {
    setBusyId(endpointId)
    setError(null)
    try {
      await deleteLlmEndpoint(endpointId)
      await refresh()
      toast.success('LLM 端点已删除')
    } catch (err) {
      setError(errorMessage(err, '删除 LLM 端点失败'))
    } finally {
      setBusyId(null)
    }
  }

  const endpoints = endpointsQuery.data ?? []
  const secrets = secretsQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      {error ? <Notice tone="danger">{error}</Notice> : null}

      {canUpdate ? (
        <form
          onSubmit={onCreate}
          className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-3"
          noValidate
        >
          <h3 className="text-xs font-semibold text-ink">添加 LLM 端点</h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Field label="名称" htmlFor="llm-name">
              <Input
                id="llm-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="gpt-4.1-mini"
              />
            </Field>
            <Field label="Provider" htmlFor="llm-provider">
              <Select
                id="llm-provider"
                value={provider}
                onChange={(event) => setProvider(event.target.value as LlmProvider)}
              >
                {LLM_PROVIDERS.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="路由层级" htmlFor="llm-tier">
              <Select
                id="llm-tier"
                value={tier}
                onChange={(event) => setTier(event.target.value as LlmTier)}
              >
                {LLM_TIERS.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Base URL" htmlFor="llm-base-url" className="sm:col-span-2">
              <Input
                id="llm-base-url"
                value={baseUrl}
                onChange={(event) => setBaseUrl(event.target.value)}
                placeholder="https://api.openai.com/v1"
                className="font-mono"
              />
            </Field>
            <Field label="模型名称" htmlFor="llm-model">
              <Input
                id="llm-model"
                value={modelName}
                onChange={(event) => setModelName(event.target.value)}
                placeholder="gpt-4.1-mini"
                className="font-mono"
              />
            </Field>
            <Field label="凭证（可选）" htmlFor="llm-secret">
              <Select
                id="llm-secret"
                value={secretId}
                onChange={(event) => setSecretId(event.target.value)}
              >
                <option value="">不使用凭证</option>
                {secrets.map((secret) => (
                  <option key={secret.id} value={secret.id}>
                    {secret.name}（{secret.secret_type}）
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="权重" htmlFor="llm-weight" hint="0–1000，默认 100">
              <Input
                id="llm-weight"
                type="number"
                min={0}
                max={1000}
                step="1"
                value={weight}
                onChange={(event) => setWeight(event.target.value)}
              />
            </Field>
          </div>
          <Button
            type="submit"
            variant="primary"
            loading={pending}
            icon={<Plus className="size-3.5" aria-hidden="true" />}
            className="self-start"
          >
            添加端点
          </Button>
        </form>
      ) : (
        <Notice tone="warn">
          当前角色没有 <span className="font-mono">workspace:update</span> 权限，仅可查看路由池。
        </Notice>
      )}

      {endpointsQuery.isPending ? <Spinner label="加载 LLM 路由池…" /> : null}
      {endpointsQuery.isError ? (
        <Notice tone="danger">LLM 路由池加载失败：{errorMessage(endpointsQuery.error)}</Notice>
      ) : null}
      {endpointsQuery.isSuccess && endpoints.length === 0 ? (
        <EmptyState title="路由池为空" description="添加至少一个 LLM 端点后，AI 编排器才能开始推理。" />
      ) : null}

      {endpoints.length > 0 ? (
        <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
          {endpoints.map((endpoint) => (
            <li key={endpoint.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-1.5 truncate text-xs font-medium text-ink">
                  {endpoint.name}
                  <Badge tone={HEALTH_TONE[endpoint.health_status] ?? 'neutral'} mono>
                    {endpoint.health_status}
                  </Badge>
                </p>
                <p className="mt-0.5 truncate font-mono text-[11px] text-ink-subtle">
                  {endpoint.provider} · {endpoint.tier} · {endpoint.model_name} · {endpoint.base_url}
                </p>
                <p className="mt-0.5 font-mono text-[10px] text-ink-subtle">
                  {endpoint.id} · 权重 {endpoint.weight} · 凭证 {shortId(endpoint.secret_vault_id) || '—'}
                </p>
              </div>
              {canUpdate ? (
                <Button
                  size="sm"
                  variant="ghost"
                  loading={busyId === endpoint.id}
                  icon={<Trash className="size-3" aria-hidden="true" />}
                  onClick={() => void onDelete(endpoint.id)}
                >
                  删除
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
