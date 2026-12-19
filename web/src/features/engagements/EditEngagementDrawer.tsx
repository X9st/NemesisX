import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, ShieldCheck, Zap } from 'lucide-react'

import { updateEngagement } from '@/api/engagements'
import { listRunners } from '@/api/runners'
import type { EngagementOut, EngagementUpdate } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Textarea } from '@/components/ui/Field'
import {
  KeyValueEditor,
  createKeyValueRow,
  keyValueRowsToRecord,
  type KeyValueRow,
  type KeyValueSuggestion,
} from '@/components/ui/KeyValueEditor'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { cn } from '@/components/ui/cn'
import { errorMessage } from '@/lib/errors'
import type { OperationMode } from '@/lib/enums'
import { toast } from '@/stores/toastStore'

interface EditEngagementDrawerProps {
  open: boolean
  workspaceId: string
  engagement: EngagementOut | null
  onClose: () => void
  onSaved?: (engagement: EngagementOut) => void
}

const MODE_OPTIONS: readonly {
  value: OperationMode
  label: string
  description: string
  icon: typeof ShieldCheck
}[] = [
  {
    value: 'READ_ONLY',
    label: '仅信息收集',
    description: '只允许只读请求，不修改目标系统数据（推荐作为默认选项）。',
    icon: ShieldCheck,
  },
  {
    value: 'ACTIVE_VERIFY',
    label: '允许漏洞验证',
    description: '允许发送写入类请求验证漏洞，可能改动目标数据，请确认已获授权。',
    icon: Zap,
  },
]

function parseOptionalNumber(text: string): number | undefined | null {
  const trimmed = text.trim()
  if (!trimmed) {
    return undefined
  }
  const value = Number(trimmed)
  if (!Number.isFinite(value) || value <= 0) {
    return null
  }
  return Math.floor(value)
}

function numberToInput(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? String(value) : ''
}

function stringValue(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

export function EditEngagementDrawer({
  open,
  workspaceId,
  engagement,
  onClose,
  onSaved,
}: EditEngagementDrawerProps) {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [target, setTarget] = useState('')
  const [operationMode, setOperationMode] = useState<OperationMode>('READ_ONLY')
  const [note, setNote] = useState('')
  const [maxSteps, setMaxSteps] = useState('')
  const [maxTokens, setMaxTokens] = useState('')
  const [runnerRows, setRunnerRows] = useState<KeyValueRow[]>([createKeyValueRow()])
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const runnersQuery = useQuery({
    queryKey: ['runners', workspaceId],
    queryFn: () => listRunners(workspaceId),
    enabled: open && Boolean(workspaceId),
    staleTime: 15_000,
  })

  useEffect(() => {
    if (!open || !engagement) {
      return
    }
    const safety = (engagement.safety_policy ?? {}) as Record<string, unknown>
    setName(engagement.name)
    setTarget(engagement.description ?? '')
    setOperationMode(engagement.operation_mode)
    setNote(typeof safety.note === 'string' ? safety.note : '')
    setMaxSteps(numberToInput(safety.max_steps))
    setMaxTokens(numberToInput(safety.max_tokens))
    const entries = Object.entries(engagement.runner_selector ?? {})
    setRunnerRows(
      entries.length > 0
        ? entries.map(([key, value]) => createKeyValueRow(key, String(value)))
        : [createKeyValueRow()],
    )
    setError(null)
  }, [open, engagement])

  const labelSuggestions = useMemo<KeyValueSuggestion[]>(() => {
    const unique = new Map<string, KeyValueSuggestion>()
    for (const runner of runnersQuery.data ?? []) {
      if (!runner.online) {
        continue
      }
      for (const [key, rawValue] of Object.entries(runner.labels ?? {})) {
        const value = String(rawValue)
        const id = `${key}=${value}`
        if (key && !unique.has(id)) {
          unique.set(id, { label: id, key, value })
        }
      }
    }
    return Array.from(unique.values()).slice(0, 12)
  }, [runnersQuery.data])
  const labelKeys = useMemo(
    () => Array.from(new Set(labelSuggestions.map((item) => item.key))),
    [labelSuggestions],
  )

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!engagement) {
      return
    }
    setError(null)
    if (!name.trim()) {
      setError('请输入任务名称')
      return
    }
    const steps = parseOptionalNumber(maxSteps)
    const tokens = parseOptionalNumber(maxTokens)
    if (steps === null) {
      setError('最大步数必须是正整数')
      return
    }
    if (tokens === null) {
      setError('最大 Token 数必须是正整数')
      return
    }
    const safetyPolicy: Record<string, unknown> = {
      ...((engagement.safety_policy ?? {}) as Record<string, unknown>),
    }
    delete safetyPolicy.max_steps
    delete safetyPolicy.max_tokens
    delete safetyPolicy.note
    if (steps !== undefined) {
      safetyPolicy.max_steps = steps
    }
    if (tokens !== undefined) {
      safetyPolicy.max_tokens = tokens
    }
    if (note.trim()) {
      safetyPolicy.note = note.trim()
    }
    const body: EngagementUpdate = {
      name: name.trim(),
      description: stringValue(target),
      operation_mode: operationMode,
      safety_policy: safetyPolicy,
      runner_selector: keyValueRowsToRecord(runnerRows),
    }
    setPending(true)
    try {
      const updated = await updateEngagement(engagement.id, body)
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['engagement', updated.id] })
      toast.success(`渗透任务「${updated.name}」已更新`)
      onSaved?.(updated)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '更新渗透任务失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title="编辑渗透任务"
      description="修改任务名称、测试目标与授权范围、运行模式及高级参数；变更会立即保存到控制面。"
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="edit-engagement-form"
            loading={pending}
          >
            保存更改
          </Button>
        </>
      }
    >
      <form
        id="edit-engagement-form"
        onSubmit={onSubmit}
        className="flex flex-col gap-4"
        noValidate
      >
        <Field label="任务名称" htmlFor="edit-engagement-name">
          <Input
            id="edit-engagement-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：订单系统越权测试"
            autoFocus
          />
        </Field>

        <Field
          label="测试目标与授权范围"
          htmlFor="edit-engagement-target"
          hint="说明目标域名 / IP、测试范围与授权边界，将作为 AI 的任务目标"
        >
          <Textarea
            id="edit-engagement-target"
            rows={3}
            value={target}
            onChange={(event) => setTarget(event.target.value)}
            placeholder="例如：测试 https://shop.example.com 订单查询接口，授权范围仅限当前测试账号可见数据"
          />
        </Field>

        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-ink-muted">运行模式</span>
          <div
            role="radiogroup"
            aria-label="运行模式"
            className="grid grid-cols-1 gap-2 sm:grid-cols-2"
          >
            {MODE_OPTIONS.map((option) => {
              const active = operationMode === option.value
              const Icon = option.icon
              return (
                <label
                  key={option.value}
                  className={cn(
                    'flex cursor-pointer flex-col gap-1.5 rounded-lg border px-3 py-2.5 transition-colors duration-150',
                    active
                      ? 'border-accent bg-accent-soft/60'
                      : 'border-line bg-canvas hover:border-line-strong',
                  )}
                >
                  <input
                    type="radio"
                    name="edit-engagement-mode"
                    value={option.value}
                    checked={active}
                    onChange={() => setOperationMode(option.value)}
                    className="sr-only"
                  />
                  <span
                    className={cn(
                      'flex items-center gap-1.5 text-xs font-medium',
                      active ? 'text-accent' : 'text-ink',
                    )}
                  >
                    <Icon className="size-3.5 shrink-0" aria-hidden="true" />
                    {option.label}
                  </span>
                  <span className="text-[13px] leading-relaxed text-ink-subtle">
                    {option.description}
                  </span>
                </label>
              )
            })}
          </div>
        </div>

        <Field label="任务描述（可选）" htmlFor="edit-engagement-note">
          <Textarea
            id="edit-engagement-note"
            rows={2}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="补充测试背景、注意事项等（可选）"
          />
        </Field>

        <details className="group rounded-lg border border-line bg-canvas/60" open>
          <summary className="flex cursor-pointer list-none items-center gap-1.5 px-3 py-2.5 text-xs font-medium text-ink-muted transition-colors hover:text-ink">
            <ChevronRight
              className="size-3.5 shrink-0 transition-transform group-open:rotate-90"
              aria-hidden="true"
            />
            高级配置
            <span className="ml-1 text-[13px] font-normal text-ink-subtle">
              步数上限 / Token 预算 / 扫描节点条件
            </span>
          </summary>
          <div className="flex flex-col gap-3 border-t border-line px-3 py-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field
                label="最大步数"
                htmlFor="edit-engagement-max-steps"
                hint="防止无限循环的步数上限（可选）"
              >
                <Input
                  id="edit-engagement-max-steps"
                  type="number"
                  min={1}
                  value={maxSteps}
                  onChange={(event) => setMaxSteps(event.target.value)}
                  placeholder="例如 80"
                />
              </Field>
              <Field
                label="最大 Token 数"
                htmlFor="edit-engagement-max-tokens"
                hint="模型调用预算上限（可选）"
              >
                <Input
                  id="edit-engagement-max-tokens"
                  type="number"
                  min={1}
                  value={maxTokens}
                  onChange={(event) => setMaxTokens(event.target.value)}
                  placeholder="例如 500000"
                />
              </Field>
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="text-xs font-medium text-ink-muted">扫描节点条件</span>
              <p className="text-[13px] text-ink-subtle">
                仅调度标签匹配的在线扫描节点；留空表示任意在线节点。
              </p>
              <KeyValueEditor
                rows={runnerRows}
                onChange={setRunnerRows}
                keyPlaceholder="标签名，如 pool"
                valuePlaceholder="标签值，如 default"
                addLabel="添加节点条件"
                keySuggestions={labelKeys}
                suggestions={labelSuggestions}
                emptyText="未设置节点条件，将使用任意在线扫描节点。"
              />
            </div>
          </div>
        </details>

        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
