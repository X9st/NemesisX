import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash, Zap } from 'lucide-react'

import {
  createLlmEndpoint,
  createSecret,
  deleteLlmEndpoint,
  listLlmEndpoints,
  listSecrets,
  testLlmEndpoint,
  testLlmEndpointDraft,
} from '@/api/settings'
import type {
  LlmEndpointCreate,
  LlmEndpointProbeOut,
  LlmEndpointProbeRequest,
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
import { cn } from '@/components/ui/cn'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { LLM_PROVIDERS, LLM_TIERS, type LlmProvider, type LlmTier } from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import {
  llmHealthLabel,
  llmHealthTone,
  llmProviderLabel,
  llmTierLabel,
  secretTypeLabel,
} from '@/lib/labels'
import { toast } from '@/stores/toastStore'

function ProbeResultNotice({ result }: { result: LlmEndpointProbeOut | null }) {
  if (!result) {
    return null
  }
  return (
    <div
      role="status"
      className={cn(
        'flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border px-2.5 py-1.5 text-[11px]',
        result.ok
          ? 'border-ok/30 bg-ok/10 text-ok'
          : 'border-danger/30 bg-danger/10 text-danger',
      )}
    >
      <span className="font-medium">{result.ok ? '连接正常' : '连接失败'}</span>
      <span className="font-mono">{result.latency_ms} ms</span>
      {typeof result.status_code === 'number' ? (
        <span className="font-mono">HTTP {result.status_code}</span>
      ) : null}
      {!result.ok && result.message ? (
        <span className="min-w-0 break-all text-ink-muted">{result.message}</span>
      ) : null}
    </div>
  )
}

export function LlmEndpointsSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canUpdate = can('workspace:update')
  const canListSecrets = can('vault:manage_secrets')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [name, setName] = useState('')
  const [provider, setProvider] = useState<LlmProvider>('OPENAI_COMPAT')
  const [tier, setTier] = useState<LlmTier>('TIER_2_WORKHORSE')
  const [baseUrl, setBaseUrl] = useState('')
  const [modelName, setModelName] = useState('')
  const [credentialChoice, setCredentialChoice] = useState('new')
  const [apiKey, setApiKey] = useState('')
  const [weight, setWeight] = useState('100')
  const [drawerError, setDrawerError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [testingDraft, setTestingDraft] = useState(false)
  const [draftResult, setDraftResult] = useState<LlmEndpointProbeOut | null>(null)

  const [pageError, setPageError] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [testingId, setTestingId] = useState<string | null>(null)
  const [testResults, setTestResults] = useState<Record<string, LlmEndpointProbeOut>>({})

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

  const resetDrawer = (): void => {
    setName('')
    setProvider('OPENAI_COMPAT')
    setTier('TIER_2_WORKHORSE')
    setBaseUrl('')
    setModelName('')
    setCredentialChoice(canListSecrets ? 'new' : 'none')
    setApiKey('')
    setWeight('100')
    setDrawerError(null)
    setDraftResult(null)
  }

  const openDrawer = (): void => {
    resetDrawer()
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    resetDrawer()
  }

  const existingSecretId =
    credentialChoice !== 'new' && credentialChoice !== 'none' ? credentialChoice : null

  const onTestDraft = async (): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setDrawerError(null)
    setDraftResult(null)
    if (!baseUrl.trim()) {
      setDrawerError('请先填写接口地址再测试连接')
      return
    }
    if (credentialChoice === 'new' && !apiKey.trim()) {
      setDrawerError('请先输入 API Key 再测试连接')
      return
    }
    const body: LlmEndpointProbeRequest = {
      provider,
      base_url: baseUrl.trim(),
      model_name: modelName.trim(),
    }
    if (credentialChoice === 'new') {
      body.api_key = apiKey.trim()
    } else if (existingSecretId) {
      body.secret_vault_id = existingSecretId
    }
    setTestingDraft(true)
    try {
      const result = await testLlmEndpointDraft(workspaceId, body)
      setDraftResult(result)
    } catch (err) {
      setDraftResult({
        ok: false,
        latency_ms: 0,
        status_code: null,
        message: errorMessage(err, '测试连接失败'),
      })
    } finally {
      setTestingDraft(false)
    }
  }

  const onCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    setDrawerError(null)
    if (!name.trim() || !baseUrl.trim() || !modelName.trim()) {
      setDrawerError('名称、接口地址与模型名称均为必填')
      return
    }
    if (credentialChoice === 'new' && !apiKey.trim()) {
      setDrawerError('请输入 API Key，或选择已有凭证 / 不使用凭证')
      return
    }
    const weightValue = weight.trim() ? Number(weight) : 100
    if (!Number.isFinite(weightValue) || weightValue < 0 || weightValue > 1000) {
      setDrawerError('权重需为 0–1000 之间的整数')
      return
    }
    setPending(true)
    try {
      let secretId: string | null = existingSecretId
      if (credentialChoice === 'new') {
        const createdSecret = await createSecret(workspaceId, {
          name: `${name.trim() || '模型端点'} · API Key`.slice(0, 160),
          secret_type: 'LLM_KEY',
          payload: { api_key: apiKey.trim() },
        })
        secretId = createdSecret.id
        await queryClient.invalidateQueries({ queryKey: ['secrets', workspaceId] })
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
      await createLlmEndpoint(workspaceId, body)
      await refresh()
      toast.success('模型端点已添加')
      closeDrawer()
    } catch (err) {
      setDrawerError(errorMessage(err, '添加模型端点失败'))
    } finally {
      setPending(false)
    }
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

  const onDelete = async (endpointId: string): Promise<void> => {
    setDeletingId(endpointId)
    setPageError(null)
    try {
      await deleteLlmEndpoint(endpointId)
      await refresh()
      toast.success('模型端点已删除')
    } catch (err) {
      setPageError(errorMessage(err, '删除模型端点失败'))
    } finally {
      setDeletingId(null)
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
            onClick={openDrawer}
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
        <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
          {endpoints.map((endpoint) => (
            <li key={endpoint.id} className="flex flex-col gap-2 px-4 py-3">
              <div className="flex flex-wrap items-start gap-2">
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-1.5 text-xs font-medium text-ink">
                    {endpoint.name}
                    <Badge tone={llmHealthTone(endpoint.health_status)}>
                      {llmHealthLabel(endpoint.health_status)}
                    </Badge>
                  </p>
                  <p className="mt-1 truncate text-[11px] text-ink-muted">
                    {llmProviderLabel(endpoint.provider)} · {llmTierLabel(endpoint.tier)} ·{' '}
                    <span className="font-mono">{endpoint.model_name}</span>
                  </p>
                  <p className="mt-0.5 truncate font-mono text-[11px] text-ink-subtle">
                    {endpoint.base_url}
                  </p>
                  <p className="mt-1 flex flex-wrap items-center gap-x-1.5 font-mono text-[10px] text-ink-subtle">
                    <ShortId id={endpoint.id} label="端点 ID" />
                    <span>· 权重 {endpoint.weight} · 关联凭证</span>
                    {endpoint.secret_vault_id ? (
                      <ShortId id={endpoint.secret_vault_id} label="凭证 ID" />
                    ) : (
                      <span>未绑定</span>
                    )}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-1">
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
                    <Button
                      size="sm"
                      variant="ghost"
                      loading={deletingId === endpoint.id}
                      icon={<Trash className="size-3" aria-hidden="true" />}
                      onClick={() => void onDelete(endpoint.id)}
                    >
                      删除
                    </Button>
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

      <SlideDrawer
        open={drawerOpen}
        title="添加模型端点"
        description="配置模型服务商、接口地址与凭证；可直接输入 API Key（提交时自动加密保存）或选择已有凭证。"
        onClose={closeDrawer}
        footer={
          <>
            <Button onClick={closeDrawer}>取消</Button>
            <Button
              variant="secondary"
              loading={testingDraft}
              icon={<Zap className="size-3.5" aria-hidden="true" />}
              onClick={() => void onTestDraft()}
            >
              测试连接
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="llm-endpoint-form"
              loading={pending}
              icon={<Plus className="size-3.5" aria-hidden="true" />}
            >
              添加端点
            </Button>
          </>
        }
      >
        <form
          id="llm-endpoint-form"
          onSubmit={onCreate}
          className="flex flex-col gap-4"
          noValidate
        >
          <Field label="名称" htmlFor="llm-name">
            <Input
              id="llm-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：生产环境主力模型"
              autoFocus
            />
          </Field>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="模型服务商" htmlFor="llm-provider">
              <Select
                id="llm-provider"
                value={provider}
                onChange={(event) => setProvider(event.target.value as LlmProvider)}
              >
                {LLM_PROVIDERS.map((item) => (
                  <option key={item} value={item}>
                    {llmProviderLabel(item)}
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
                    {llmTierLabel(item)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field
            label="接口地址（Base URL）"
            htmlFor="llm-base-url"
            hint="例如 https://api.openai.com/v1 或 http://localhost:11434"
          >
            <Input
              id="llm-base-url"
              value={baseUrl}
              onChange={(event) => setBaseUrl(event.target.value)}
              placeholder="https://api.openai.com/v1"
              className="font-mono"
            />
          </Field>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="模型名称" htmlFor="llm-model">
              <Input
                id="llm-model"
                value={modelName}
                onChange={(event) => setModelName(event.target.value)}
                placeholder="gpt-4.1-mini"
                className="font-mono"
              />
            </Field>
            <Field label="权重" htmlFor="llm-weight" hint="0–1000，默认 100">
              <Input
                id="llm-weight"
                type="number"
                min={0}
                max={1000}
                step={1}
                value={weight}
                onChange={(event) => setWeight(event.target.value)}
              />
            </Field>
          </div>
          <Field label="凭证" htmlFor="llm-credential">
            <Select
              id="llm-credential"
              value={credentialChoice}
              onChange={(event) => {
                setCredentialChoice(event.target.value)
                setDrawerError(null)
              }}
            >
              {canListSecrets ? (
                <option value="new">直接输入 API Key（自动加密保存）</option>
              ) : null}
              {secrets.map((secret) => (
                <option key={secret.id} value={secret.id}>
                  {secret.name}（{secretTypeLabel(secret.secret_type)}）
                </option>
              ))}
              <option value="none">不使用凭证</option>
            </Select>
          </Field>
          {credentialChoice === 'new' && canListSecrets ? (
            <Field
              label="API Key"
              htmlFor="llm-api-key"
              hint="提交或测试连接时使用，保存端点前会自动加密存入凭证管理"
            >
              <Input
                id="llm-api-key"
                type="password"
                autoComplete="new-password"
                value={apiKey}
                onChange={(event) => setApiKey(event.target.value)}
                placeholder="sk-..."
                className="font-mono"
              />
            </Field>
          ) : null}

          <ProbeResultNotice result={draftResult} />
          {drawerError ? <Notice tone="danger">{drawerError}</Notice> : null}
        </form>
      </SlideDrawer>
    </div>
  )
}
