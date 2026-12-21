import { useEffect, useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Save } from 'lucide-react'

import { createMcpServer, updateMcpServer } from '@/api/extensions'
import { listSecrets } from '@/api/settings'
import type { McpServerOut, McpTransport, SecretOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select, Textarea } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Switch } from '@/components/ui/Switch'
import { usePermissions } from '@/hooks/usePermissions'
import { MCP_TRANSPORTS, type McpTransport as McpTransportValue } from '@/lib/enums'
import { errorMessage } from '@/lib/errors'
import { mcpTransportLabel, secretTypeLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

interface McpServerDrawerProps {
  open: boolean
  workspaceId: string
  server: McpServerOut | null
  onClose: () => void
}

type CredentialMode = 'inline' | 'existing' | 'none'

export function McpServerDrawer({
  open,
  workspaceId,
  server,
  onClose,
}: McpServerDrawerProps) {
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canListSecrets = can('vault:manage_secrets')
  const editing = Boolean(server)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [transport, setTransport] = useState<McpTransportValue>(
    (server?.transport as McpTransport | undefined) ?? 'streamable_http',
  )
  const [endpointUrl, setEndpointUrl] = useState('')
  const [credentialMode, setCredentialMode] = useState<CredentialMode>('inline')
  const [token, setToken] = useState('')
  const [secretId, setSecretId] = useState('')
  const [isEnabled, setIsEnabled] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const secretsQuery = useQuery({
    queryKey: ['secrets', workspaceId],
    queryFn: () => listSecrets(workspaceId),
    enabled: open && Boolean(workspaceId) && canListSecrets,
    staleTime: 15_000,
  })

  useEffect(() => {
    if (!open) {
      return
    }
    setError(null)
    setToken('')
    if (server) {
      setName(server.name)
      setDescription(server.description)
      setTransport(server.transport)
      setEndpointUrl(server.endpoint_url)
      setIsEnabled(server.is_enabled)
      setSecretId(server.secret_id ?? '')
      setCredentialMode(server.secret_id ? 'existing' : 'none')
    } else {
      setName('')
      setDescription('')
      setTransport('streamable_http')
      setEndpointUrl('')
      setCredentialMode(canListSecrets ? 'inline' : 'none')
      setSecretId('')
      setIsEnabled(true)
    }
  }, [open, server, canListSecrets])

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const secrets = secretsQuery.data ?? []

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    setError(null)
    if (!name.trim()) {
      setError('请输入 MCP 服务名称')
      return
    }
    if (!endpointUrl.trim()) {
      setError('请输入 MCP Endpoint URL')
      return
    }
    if (credentialMode === 'inline' && !token.trim()) {
      setError('请输入 Token，或选择已有凭证 / 无需凭证')
      return
    }
    if (credentialMode === 'existing' && !secretId) {
      setError('请选择已有凭证')
      return
    }
    setPending(true)
    try {
      if (server) {
        await updateMcpServer(workspaceId, server.id, {
          name: name.trim(),
          description: description.trim(),
          transport,
          endpoint_url: endpointUrl.trim(),
          is_enabled: isEnabled,
          ...(credentialMode === 'inline'
            ? { api_key: token.trim() }
            : credentialMode === 'existing'
              ? { secret_id: secretId }
              : { secret_id: null }),
        })
        toast.success(`MCP 服务「${name.trim()}」已更新`)
      } else {
        await createMcpServer(workspaceId, {
          name: name.trim(),
          description: description.trim(),
          transport,
          endpoint_url: endpointUrl.trim(),
          is_enabled: isEnabled,
          ...(credentialMode === 'inline'
            ? { api_key: token.trim() }
            : credentialMode === 'existing'
              ? { secret_id: secretId }
              : {}),
        })
        toast.success(`MCP 服务「${name.trim()}」已创建，可点击「同步 / 测活」拉取工具`)
      }
      await queryClient.invalidateQueries({ queryKey: ['mcp-servers', workspaceId] })
      if (credentialMode === 'inline') {
        await queryClient.invalidateQueries({ queryKey: ['secrets', workspaceId] })
      }
      onClose()
    } catch (err) {
      setError(errorMessage(err, editing ? '更新 MCP 服务失败' : '创建 MCP 服务失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title={editing ? '编辑 MCP 服务' : '新建 MCP 服务'}
      description="接入外部 MCP 工具服务（Streamable HTTP / SSE）。Token 仅经加密后保存至凭证管理，不会明文落库或回显。"
      onClose={close}
      widthClassName="sm:w-[580px] sm:max-w-[46vw] sm:min-w-[460px]"
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="mcp-server-form"
            loading={pending}
            icon={<Save className="size-3.5" aria-hidden="true" />}
          >
            {editing ? '保存更改' : '创建服务'}
          </Button>
        </>
      }
    >
      <form id="mcp-server-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field label="服务名称" htmlFor="mcp-name">
          <Input
            id="mcp-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：资产测绘 MCP"
            autoFocus
          />
        </Field>
        <Field label="描述" htmlFor="mcp-description">
          <Textarea
            id="mcp-description"
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="说明该 MCP 服务提供的能力与适用场景（可选）"
          />
        </Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="传输协议" htmlFor="mcp-transport">
            <Select
              id="mcp-transport"
              value={transport}
              onChange={(event) => setTransport(event.target.value as McpTransportValue)}
            >
              {MCP_TRANSPORTS.map((item) => (
                <option key={item} value={item}>
                  {mcpTransportLabel(item)}
                </option>
              ))}
            </Select>
          </Field>
          <div className="flex items-center justify-between gap-3 rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
            <div className="min-w-0">
              <p className="text-xs font-medium text-ink">启用服务</p>
              <p className="mt-0.5 text-[13px] text-ink-subtle">停用后任务不会加载该服务</p>
            </div>
            <Switch
              checked={isEnabled}
              onChange={setIsEnabled}
              label={isEnabled ? '停用 MCP 服务' : '启用 MCP 服务'}
            />
          </div>
        </div>
        <Field
          label="Endpoint URL"
          htmlFor="mcp-endpoint"
          hint="例如 https://mcp.example.com/mcp（Streamable HTTP）或 https://mcp.example.com/sse（SSE）；内网地址需加入 MCP_ALLOWED_HOSTS 白名单"
        >
          <Input
            id="mcp-endpoint"
            value={endpointUrl}
            onChange={(event) => setEndpointUrl(event.target.value)}
            placeholder="https://mcp.example.com/mcp"
            className="font-mono"
          />
        </Field>

        {canListSecrets ? (
          <Field label="凭证方式" htmlFor="mcp-credential-mode">
            <Select
              id="mcp-credential-mode"
              value={credentialMode}
              onChange={(event) => {
                setCredentialMode(event.target.value as CredentialMode)
                setError(null)
              }}
            >
              <option value="inline">直接输入 Token（自动存入凭证管理）</option>
              <option value="existing">使用已有凭证</option>
              <option value="none">无需凭证</option>
            </Select>
          </Field>
        ) : null}

        {credentialMode === 'inline' ? (
          <Field
            label={editing ? '新的 Token（可选，填写后轮换）' : 'Token'}
            htmlFor="mcp-token"
            hint="以 Authorization: Bearer <Token> 发送；提交时自动加密保存到凭证管理"
          >
            <Input
              id="mcp-token"
              type="password"
              autoComplete="new-password"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="输入 Bearer Token / API Key"
              className="font-mono"
            />
          </Field>
        ) : null}

        {credentialMode === 'existing' && canListSecrets ? (
          <Field label="已有凭证" htmlFor="mcp-secret">
            <Select
              id="mcp-secret"
              value={secretId}
              onChange={(event) => setSecretId(event.target.value)}
            >
              <option value="">请选择凭证</option>
              {secrets.map((secret: SecretOut) => (
                <option key={secret.id} value={secret.id}>
                  {secret.name}（{secretTypeLabel(secret.secret_type)}）
                </option>
              ))}
              {editing && server?.secret_id && !secrets.some((s) => s.id === server.secret_id) ? (
                <option value={server.secret_id}>当前绑定凭证</option>
              ) : null}
            </Select>
          </Field>
        ) : null}

        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
