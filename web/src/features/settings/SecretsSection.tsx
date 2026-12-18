import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, Plus, Trash } from 'lucide-react'

import { createSecret, deleteSecret, listSecrets, revealSecret } from '@/api/settings'
import type { SecretRevealOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input, Select, Textarea } from '@/components/ui/Field'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { Notice } from '@/components/ui/Notice'
import { Spinner } from '@/components/ui/Spinner'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { SECRET_TYPES, type SecretType } from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { toast } from '@/stores/toastStore'

const DEFAULT_PAYLOAD = '{\n  "value": ""\n}'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function SecretsSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canManage = can('vault:manage_secrets')
  const [name, setName] = useState('')
  const [secretType, setSecretType] = useState<SecretType>('LLM_KEY')
  const [payloadText, setPayloadText] = useState(DEFAULT_PAYLOAD)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [revealed, setRevealed] = useState<SecretRevealOut | null>(null)

  const secretsQuery = useQuery({
    queryKey: ['secrets', workspaceId],
    queryFn: () => listSecrets(workspaceId ?? ''),
    enabled: Boolean(workspaceId) && canManage,
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['secrets', workspaceId] })
  }

  const onCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    if (!name.trim()) {
      setError('请输入凭证名称')
      return
    }
    let parsed: unknown
    try {
      parsed = JSON.parse(payloadText)
    } catch {
      setError('载荷 JSON 解析失败，请检查语法')
      return
    }
    if (!isRecord(parsed) || Object.keys(parsed).length === 0) {
      setError('载荷必须是非空 JSON 对象，例如 {"api_key": "sk-..."}')
      return
    }
    setPending(true)
    setError(null)
    try {
      await createSecret(workspaceId, {
        name: name.trim(),
        secret_type: secretType,
        payload: parsed,
      })
      setName('')
      setPayloadText(DEFAULT_PAYLOAD)
      await refresh()
      toast.success('凭证已加密存入保险箱')
    } catch (err) {
      setError(errorMessage(err, '创建凭证失败'))
    } finally {
      setPending(false)
    }
  }

  const onReveal = async (secretId: string): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setBusyId(secretId)
    setError(null)
    try {
      const result = await revealSecret(workspaceId, secretId)
      setRevealed(result)
    } catch (err) {
      setError(errorMessage(err, '查看凭证失败'))
    } finally {
      setBusyId(null)
    }
  }

  const onDelete = async (secretId: string): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setBusyId(secretId)
    setError(null)
    try {
      await deleteSecret(workspaceId, secretId)
      if (revealed?.id === secretId) {
        setRevealed(null)
      }
      await refresh()
      toast.success('凭证已删除')
    } catch (err) {
      setError(errorMessage(err, '删除凭证失败'))
    } finally {
      setBusyId(null)
    }
  }

  if (!canManage) {
    return (
      <Notice tone="warn">
        当前角色没有 <span className="font-mono">vault:manage_secrets</span> 权限，无法查看或管理凭证保险箱。
      </Notice>
    )
  }

  const secrets = secretsQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      {error ? <Notice tone="danger">{error}</Notice> : null}

      <form
        onSubmit={onCreate}
        className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-3"
        noValidate
      >
        <h3 className="text-xs font-semibold text-ink">新建凭证</h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Field label="名称" htmlFor="secret-name">
            <Input
              id="secret-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：openai-prod-key"
            />
          </Field>
          <Field label="类型" htmlFor="secret-type">
            <Select
              id="secret-type"
              value={secretType}
              onChange={(event) => setSecretType(event.target.value as SecretType)}
            >
              {SECRET_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="载荷（JSON 对象）" htmlFor="secret-payload" className="sm:col-span-1">
            <Textarea
              id="secret-payload"
              rows={3}
              value={payloadText}
              onChange={(event) => setPayloadText(event.target.value)}
              className="text-[11px]"
            />
          </Field>
        </div>
        <p className="-mt-1 text-[11px] text-ink-subtle">
          载荷将以 AES-256-GCM 加密为 <span className="font-mono">enc:v1:…</span> 后存库，明文永不落日志。
        </p>
        <Button
          type="submit"
          variant="primary"
          loading={pending}
          icon={<Plus className="size-3.5" aria-hidden="true" />}
          className="self-start"
        >
          保存凭证
        </Button>
      </form>

      {revealed ? (
        <div className="rounded-lg border border-warn/40 bg-warn/10 p-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-medium text-warn">
              已解密：{revealed.name}（{revealed.secret_type}）— 本次查看已写入审计日志
            </p>
            <Button size="sm" variant="ghost" onClick={() => setRevealed(null)}>
              隐藏
            </Button>
          </div>
          <div className="mt-2">
            <JsonBlock value={revealed.payload} maxHeightClass="max-h-40" />
          </div>
        </div>
      ) : null}

      {secretsQuery.isPending ? <Spinner label="加载凭证…" /> : null}
      {secretsQuery.isError ? (
        <Notice tone="danger">凭证列表加载失败：{errorMessage(secretsQuery.error)}</Notice>
      ) : null}
      {secretsQuery.isSuccess && secrets.length === 0 ? (
        <EmptyState title="保险箱为空" description="保存 LLM API Key、Git Token 或目标认证凭证，供战役与模型路由安全引用。" />
      ) : null}

      {secrets.length > 0 ? (
        <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
          {secrets.map((secret) => (
            <li key={secret.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium text-ink">{secret.name}</p>
                <p className="mt-0.5 font-mono text-[11px] text-ink-subtle">
                  {secret.id} · 更新于 {formatDateTime(secret.updated_at)}
                </p>
              </div>
              <Badge tone="accent" mono>
                {secret.secret_type}
              </Badge>
              <Button
                size="sm"
                variant="ghost"
                loading={busyId === secret.id}
                icon={<Eye className="size-3" aria-hidden="true" />}
                onClick={() => void onReveal(secret.id)}
              >
                查看
              </Button>
              <Button
                size="sm"
                variant="ghost"
                loading={busyId === secret.id}
                icon={<Trash className="size-3" aria-hidden="true" />}
                onClick={() => void onDelete(secret.id)}
              >
                删除
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
