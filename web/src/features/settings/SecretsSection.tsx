import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, Plus, Trash } from 'lucide-react'

import { createSecret, deleteSecret, listSecrets, revealSecret } from '@/api/settings'
import type { SecretRevealOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, Input, Select } from '@/components/ui/Field'
import { JsonBlock } from '@/components/ui/JsonBlock'
import {
  KeyValueEditor,
  createKeyValueRow,
  keyValueRowsToRecord,
  type KeyValueRow,
} from '@/components/ui/KeyValueEditor'
import { Notice } from '@/components/ui/Notice'
import { SectionToolbar } from '@/components/ui/SectionToolbar'
import { ShortId } from '@/components/ui/ShortId'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Spinner } from '@/components/ui/Spinner'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { SECRET_TYPES, type SecretType } from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { secretTypeLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

export function SecretsSection() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canManage = can('vault:manage_secrets')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [name, setName] = useState('')
  const [secretType, setSecretType] = useState<SecretType>('LLM_KEY')
  const [llmKey, setLlmKey] = useState('')
  const [gitToken, setGitToken] = useState('')
  const [webhookSecret, setWebhookSecret] = useState('')
  const [authRows, setAuthRows] = useState<KeyValueRow[]>([createKeyValueRow()])
  const [drawerError, setDrawerError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const [pageError, setPageError] = useState<string | null>(null)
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

  const resetDrawer = (): void => {
    setName('')
    setSecretType('LLM_KEY')
    setLlmKey('')
    setGitToken('')
    setWebhookSecret('')
    setAuthRows([createKeyValueRow()])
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

  const buildPayload = (): Record<string, string> | null => {
    if (secretType === 'LLM_KEY') {
      const value = llmKey.trim()
      if (!value) {
        setDrawerError('请输入模型 API Key')
        return null
      }
      return { api_key: value }
    }
    if (secretType === 'GIT_TOKEN') {
      const value = gitToken.trim()
      if (!value) {
        setDrawerError('请输入代码仓库访问令牌')
        return null
      }
      return { token: value }
    }
    if (secretType === 'WEBHOOK_SECRET') {
      const value = webhookSecret.trim()
      if (!value) {
        setDrawerError('请输入 Webhook 签名密钥')
        return null
      }
      return { secret: value }
    }
    const record = keyValueRowsToRecord(authRows)
    if (Object.keys(record).length === 0) {
      setDrawerError('请至少填写一组认证信息（如 Authorization / Cookie）')
      return null
    }
    return record
  }

  const onCreate = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!workspaceId) {
      return
    }
    setDrawerError(null)
    if (!name.trim()) {
      setDrawerError('请输入凭证名称')
      return
    }
    const payload = buildPayload()
    if (payload === null) {
      return
    }
    setPending(true)
    try {
      await createSecret(workspaceId, {
        name: name.trim(),
        secret_type: secretType,
        payload,
      })
      await refresh()
      toast.success('凭证已加密保存')
      closeDrawer()
    } catch (err) {
      setDrawerError(errorMessage(err, '创建凭证失败'))
    } finally {
      setPending(false)
    }
  }

  const onReveal = async (secretId: string): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setBusyId(secretId)
    setPageError(null)
    try {
      const result = await revealSecret(workspaceId, secretId)
      setRevealed(result)
    } catch (err) {
      setPageError(errorMessage(err, '查看凭证失败'))
    } finally {
      setBusyId(null)
    }
  }

  const onDelete = async (secretId: string): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setBusyId(secretId)
    setPageError(null)
    try {
      await deleteSecret(workspaceId, secretId)
      if (revealed?.id === secretId) {
        setRevealed(null)
      }
      await refresh()
      toast.success('凭证已删除')
    } catch (err) {
      setPageError(errorMessage(err, '删除凭证失败'))
    } finally {
      setBusyId(null)
    }
  }

  if (!canManage) {
    return (
      <div className="flex flex-col gap-4">
        <SectionToolbar
          title="凭证管理"
          description="集中加密保存模型 API 密钥、代码仓库令牌与目标系统凭证，供任务与模型路由安全引用。"
        />
        <Notice tone="warn">当前角色没有凭证管理权限，无法查看或管理凭证。</Notice>
      </div>
    )
  }

  const secrets = secretsQuery.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <SectionToolbar
        title="凭证管理"
        description="集中加密保存模型 API 密钥、代码仓库令牌与目标系统凭证，供任务与模型路由安全引用；明文不会回显在列表中。"
        action={
          <Button
            variant="primary"
            icon={<Plus className="size-3.5" aria-hidden="true" />}
            onClick={openDrawer}
          >
            新建凭证
          </Button>
        }
      />

      {pageError ? <Notice tone="danger">{pageError}</Notice> : null}

      {revealed ? (
        <div className="rounded-lg border border-warn/40 bg-warn/10 p-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-medium text-warn">
              已解密：{revealed.name}（{secretTypeLabel(revealed.secret_type)}）— 本次查看已写入审计日志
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

      {secretsQuery.isPending ? <Spinner label="正在加载凭证…" /> : null}
      {secretsQuery.isError ? (
        <Notice tone="danger">凭证列表加载失败：{errorMessage(secretsQuery.error)}</Notice>
      ) : null}
      {secretsQuery.isSuccess && secrets.length === 0 ? (
        <EmptyState
          title="还没有保存凭证"
          description="点击右上角「新建凭证」，保存模型 API 密钥、代码仓库令牌或目标系统凭证，供渗透任务与模型路由安全引用。"
        />
      ) : null}

      {secrets.length > 0 ? (
        <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
          {secrets.map((secret) => (
            <li key={secret.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium text-ink">{secret.name}</p>
                <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 font-mono text-[11px] text-ink-subtle">
                  <ShortId id={secret.id} label="凭证 ID" />
                  <span>· 更新于 {formatDateTime(secret.updated_at)}</span>
                </p>
              </div>
              <Badge tone="accent">{secretTypeLabel(secret.secret_type)}</Badge>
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

      <SlideDrawer
        open={drawerOpen}
        title="新建凭证"
        description="凭证会以 AES-256-GCM 加密保存，明文不会写入日志；请根据凭证类型填写对应内容。"
        onClose={closeDrawer}
        footer={
          <>
            <Button onClick={closeDrawer}>取消</Button>
            <Button
              variant="primary"
              type="submit"
              form="secret-form"
              loading={pending}
              icon={<Plus className="size-3.5" aria-hidden="true" />}
            >
              保存凭证
            </Button>
          </>
        }
      >
        <form id="secret-form" onSubmit={onCreate} className="flex flex-col gap-4" noValidate>
          <Field label="凭证名称" htmlFor="secret-name">
            <Input
              id="secret-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：生产环境订单服务凭证"
              autoFocus
            />
          </Field>
          <Field label="凭证类型" htmlFor="secret-type">
            <Select
              id="secret-type"
              value={secretType}
              onChange={(event) => {
                setSecretType(event.target.value as SecretType)
                setDrawerError(null)
              }}
            >
              {SECRET_TYPES.map((type) => (
                <option key={type} value={type}>
                  {secretTypeLabel(type)}
                </option>
              ))}
            </Select>
          </Field>

          {secretType === 'LLM_KEY' ? (
            <Field label="API Key" htmlFor="secret-llm-key" hint="例如 sk-...，将用于模型路由调用">
              <Input
                id="secret-llm-key"
                type="password"
                autoComplete="new-password"
                value={llmKey}
                onChange={(event) => setLlmKey(event.target.value)}
                placeholder="sk-..."
                className="font-mono"
              />
            </Field>
          ) : null}

          {secretType === 'GIT_TOKEN' ? (
            <Field label="访问令牌" htmlFor="secret-git-token" hint="GitHub / GitLab 等代码仓库的访问令牌">
              <Input
                id="secret-git-token"
                type="password"
                autoComplete="new-password"
                value={gitToken}
                onChange={(event) => setGitToken(event.target.value)}
                placeholder="ghp_... / glpat-..."
                className="font-mono"
              />
            </Field>
          ) : null}

          {secretType === 'WEBHOOK_SECRET' ? (
            <Field label="签名密钥" htmlFor="secret-webhook" hint="用于通知回调的签名校验">
              <Input
                id="secret-webhook"
                type="password"
                autoComplete="new-password"
                value={webhookSecret}
                onChange={(event) => setWebhookSecret(event.target.value)}
                placeholder="输入签名密钥"
                className="font-mono"
              />
            </Field>
          ) : null}

          {secretType === 'TARGET_AUTH' ? (
            <div className="flex flex-col gap-1.5">
              <span className="text-xs font-medium text-ink-muted">认证信息键值</span>
              <p className="text-[11px] text-ink-subtle">
                例如键 Authorization 对应值 Bearer token，或键 Cookie 对应会话 Cookie。
              </p>
              <KeyValueEditor
                rows={authRows}
                onChange={setAuthRows}
                keyPlaceholder="例如：Authorization"
                valuePlaceholder="例如：Bearer eyJ..."
                addLabel="添加认证字段"
                emptyText="尚未填写认证信息。"
              />
            </div>
          ) : null}

          {drawerError ? <Notice tone="danger">{drawerError}</Notice> : null}
        </form>
      </SlideDrawer>
    </div>
  )
}
