import { useEffect, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Lock, RotateCcw, Save, ShieldCheck, Zap } from 'lucide-react'

import { resetBuiltinTool, updateBuiltinTool } from '@/api/extensions'
import type { BuiltinToolOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Field, Textarea } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Switch } from '@/components/ui/Switch'
import { describeParameters } from '@/features/tools/builtinToolSchema'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface BuiltinToolDrawerProps {
  open: boolean
  workspaceId: string
  tool: BuiltinToolOut | null
  canEdit: boolean
  onClose: () => void
}

export function BuiltinToolDrawer({
  open,
  workspaceId,
  tool,
  canEdit,
  onClose,
}: BuiltinToolDrawerProps) {
  const queryClient = useQueryClient()
  const [isEnabled, setIsEnabled] = useState(true)
  const [prompt, setPrompt] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [resetting, setResetting] = useState(false)

  useEffect(() => {
    if (!open || !tool) {
      return
    }
    setIsEnabled(tool.is_enabled)
    setPrompt(tool.custom_prompt ?? '')
    setError(null)
  }, [open, tool])

  if (!tool) {
    return null
  }

  const schema = describeParameters(tool.parameters_schema ?? {})
  const baseline = tool.is_enabled === true && (tool.custom_prompt ?? null) === null
  const dirty = isEnabled !== tool.is_enabled || (prompt.trim() || null) !== (tool.custom_prompt ?? null)
  const close = (): void => {
    if (!pending && !resetting) {
      setError(null)
      onClose()
    }
  }

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['builtin-tools', workspaceId] })
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!canEdit) {
      return
    }
    setError(null)
    setPending(true)
    try {
      await updateBuiltinTool(workspaceId, tool.name, {
        is_enabled: tool.is_core ? true : isEnabled,
        custom_prompt: prompt.trim() ? prompt.trim() : null,
      })
      await refresh()
      toast.success(`内置工具「${tool.display_name}」配置已保存`)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '保存内置工具配置失败'))
    } finally {
      setPending(false)
    }
  }

  const onReset = async (): Promise<void> => {
    if (!canEdit) {
      return
    }
    setError(null)
    setResetting(true)
    try {
      await resetBuiltinTool(workspaceId, tool.name)
      await refresh()
      toast.success(`内置工具「${tool.display_name}」已恢复默认配置`)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '恢复默认配置失败'))
    } finally {
      setResetting(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title={tool.display_name}
      description={`${tool.name} · ${tool.category}`}
      onClose={close}
      widthClassName="sm:w-[560px] sm:max-w-[44vw] sm:min-w-[440px]"
      footer={
        <>
          <Button onClick={close} disabled={pending || resetting}>
            关闭
          </Button>
          {canEdit ? (
            <>
              <Button
                variant="secondary"
                loading={resetting}
                disabled={pending || baseline}
                title={baseline ? '当前已是默认配置' : '恢复默认启停状态并清空调用提示词'}
                icon={<RotateCcw className="size-3.5" aria-hidden="true" />}
                onClick={() => void onReset()}
              >
                恢复默认
              </Button>
              <Button
                variant="primary"
                type="submit"
                form="builtin-tool-form"
                loading={pending}
                disabled={resetting || !dirty}
                icon={<Save className="size-3.5" aria-hidden="true" />}
              >
                保存配置
              </Button>
            </>
          ) : null}
        </>
      }
    >
      <div className="flex flex-col gap-5">
        <div className="grid grid-cols-2 gap-2.5">
          <div className="rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
            <p className="text-[12px] text-ink-subtle">安全模式</p>
            <div className="mt-1">
              {tool.requires_active_mode ? (
                <Badge tone="warn">
                  <Zap className="size-3" aria-hidden="true" />
                  需漏洞验证
                </Badge>
              ) : (
                <Badge tone="ok">
                  <ShieldCheck className="size-3" aria-hidden="true" />
                  只读可用
                </Badge>
              )}
            </div>
          </div>
          <div className="rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
            <p className="text-[12px] text-ink-subtle">累计调用次数</p>
            <p className="mt-1 font-mono text-sm font-semibold text-ink">
              {tool.call_count} 次
            </p>
          </div>
          <div className="col-span-2 rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
            <p className="text-[12px] text-ink-subtle">绑定角色</p>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {tool.bound_roles.map((role) => (
                <Badge key={role} tone="neutral">
                  {role}
                </Badge>
              ))}
              {!tool.is_enabled ? <Badge tone="neutral">已停用</Badge> : null}
              {tool.is_core ? (
                <Badge tone="neutral" title="核心内置工具始终启用">
                  <Lock className="size-3" aria-hidden="true" />
                  核心工具
                </Badge>
              ) : null}
            </div>
          </div>
        </div>

        <section className="flex flex-col gap-1.5">
          <h3 className="text-xs font-semibold text-ink">功能说明</h3>
          <p className="text-sm leading-relaxed text-ink-muted">{tool.description}</p>
          <p className="text-[13px] leading-relaxed text-ink-subtle">
            {tool.requires_active_mode
              ? '该工具仅在任务运行模式为「允许漏洞验证」时对 Agent 可见；只读任务会自动屏蔽。'
              : '该工具在只读与允许漏洞验证两种任务模式下均对 Agent 可见。'}
          </p>
        </section>

        <section className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold text-ink">参数定义</h3>
            <span className="text-[12px] text-ink-subtle">{schema.fields.length} 个参数</span>
          </div>
          {schema.fields.length === 0 ? (
            <p className="rounded-md border border-dashed border-line px-3 py-3 text-[13px] text-ink-subtle">
              该工具无需输入参数。
            </p>
          ) : (
            <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-canvas">
              {schema.fields.map((field) => (
                <li key={field.name} className="flex flex-col gap-1 px-3 py-2.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[13px] font-semibold text-ink">
                      {field.name}
                    </span>
                    <Badge tone="neutral" mono className="px-1.5 text-[12px]">
                      {field.type}
                    </Badge>
                    {field.required ? (
                      <Badge tone="warn" className="px-1.5 text-[12px]">
                        必填
                      </Badge>
                    ) : (
                      <Badge tone="neutral" className="px-1.5 text-[12px]">
                        可选
                      </Badge>
                    )}
                  </div>
                  {field.description ? (
                    <p className="text-[13px] leading-relaxed text-ink-muted">
                      {field.description}
                    </p>
                  ) : null}
                  {field.enumValues.length > 0 ? (
                    <p className="text-[12px] text-ink-subtle">
                      可选值：
                      <span className="font-mono text-ink-muted">
                        {field.enumValues.join(' / ')}
                      </span>
                    </p>
                  ) : null}
                  {field.defaultValue !== null ? (
                    <p className="text-[12px] text-ink-subtle">
                      默认值：
                      <span className="font-mono text-ink-muted">{field.defaultValue}</span>
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          {schema.hasAdditional ? (
            <p className="text-[12px] text-ink-subtle">该工具允许额外自定义参数。</p>
          ) : null}
        </section>

        {canEdit ? (
          <form id="builtin-tool-form" onSubmit={onSubmit} className="flex flex-col gap-4">
            <section className="flex flex-col gap-3 border-t border-line pt-4">
              <h3 className="text-xs font-semibold text-ink">工作空间配置</h3>
              <div className="flex items-center justify-between gap-3 rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
                <div className="min-w-0">
                  <p className="text-xs font-medium text-ink">启用工具</p>
                  <p className="mt-0.5 text-[13px] leading-relaxed text-ink-subtle">
                    {tool.is_core
                      ? '核心内置工具始终启用，仅支持调整调用提示词'
                      : '停用后当前工作空间的任务不会向 Agent 暴露该工具'}
                  </p>
                </div>
                <Switch
                  checked={tool.is_core ? true : isEnabled}
                  onChange={setIsEnabled}
                  label={tool.is_core ? `核心工具 ${tool.display_name} 始终启用` : `启用内置工具 ${tool.display_name}`}
                  disabled={tool.is_core || pending || resetting}
                />
              </div>
              <Field
                label="调用提示词"
                htmlFor="builtin-tool-prompt"
                hint="可选：补充调用时机、注意事项或参数约定，将追加到工具描述中辅助 Agent 决策；留空保存即清除"
              >
                <Textarea
                  id="builtin-tool-prompt"
                  rows={4}
                  maxLength={2000}
                  value={prompt}
                  onChange={(event) => setPrompt(event.target.value)}
                  placeholder="例如：优先在确认历史漏洞模式时调用，并携带目标域名关键词"
                  disabled={pending || resetting}
                />
              </Field>
              <p className="text-right font-mono text-[12px] text-ink-subtle">
                {prompt.length}/2000
              </p>
            </section>
            {error ? <Notice tone="danger">{error}</Notice> : null}
          </form>
        ) : (
          <Notice tone="info">仅工作空间所有者可调整内置工具的启停状态与调用提示词。</Notice>
        )}
      </div>
    </SlideDrawer>
  )
}
