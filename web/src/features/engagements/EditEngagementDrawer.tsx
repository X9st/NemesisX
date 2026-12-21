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
import { ScopeWhitelistPreview } from '@/features/engagements/ScopeWhitelistPreview'
import { appendScopeHosts, extractScopeHosts } from '@/features/engagements/scopePreview'
import { errorMessage } from '@/lib/errors'
import type { OperationMode } from '@/lib/enums'
import { toast } from '@/stores/toastStore'

interface EditEngagementDrawerProps {
  open: boolean
  workspaceId: string
  engagement: EngagementOut | null
  onClose: () => void
  onSaved?: (engagement: EngagementOut) => void
  surfaceClassName?: string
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

function parseOptionalStepLimit(text: string): number | undefined | null {
  const trimmed = text.trim()
  if (!trimmed) {
    return undefined
  }
  const value = Number(trimmed)
  if (!Number.isFinite(value) || value < 0) {
    return null
  }
  return Math.floor(value)
}

function parseBranchLimit(text: string): number | null {
  const trimmed = text.trim()
  if (!trimmed) {
    return 8
  }
  const value = Number(trimmed)
  if (!Number.isInteger(value) || value < 1 || value > 12) {
    return null
  }
  return value
}

function parseConcurrencyLimit(text: string): number | null {
  const trimmed = text.trim()
  if (!trimmed) {
    return 3
  }
  const value = Number(trimmed)
  if (!Number.isInteger(value) || value < 1 || value > 5) {
    return null
  }
  return value
}

/** Token budget: empty or 0 means unlimited. */
function parseOptionalTokenBudget(text: string): number | null {
  const trimmed = text.trim()
  if (!trimmed) {
    return 0
  }
  const value = Number(trimmed)
  if (!Number.isFinite(value) || value < 0) {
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
  surfaceClassName,
}: EditEngagementDrawerProps) {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [target, setTarget] = useState('')
  const [operationMode, setOperationMode] = useState<OperationMode>('READ_ONLY')
  const [note, setNote] = useState('')
  const [maxSteps, setMaxSteps] = useState('')
  const [maxTokens, setMaxTokens] = useState('')
  const [maxConcurrency, setMaxConcurrency] = useState('3')
  const [maxBranches, setMaxBranches] = useState('8')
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
    setMaxTokens(numberToInput(safety.token_budget ?? safety.max_tokens))
    setMaxConcurrency(String(safety.max_concurrency ?? 3))
    setMaxBranches(String(safety.max_branches ?? 8))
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
  const targetHosts = useMemo(() => extractScopeHosts(target), [target])
  const noteHosts = useMemo(() => extractScopeHosts(note), [note])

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
    if (!target.trim()) {
      setError('请填写测试目标与白名单范围')
      return
    }
    if (targetHosts.length === 0 && noteHosts.length > 0) {
      setError(
        `「任务指令与规则」中识别到 ${noteHosts.join('、')}，但「测试目标与白名单范围」中未提取到有效 URL、域名或 IP；请补充到白名单范围或点击“填入白名单范围”`,
      )
      return
    }
    const steps = parseOptionalStepLimit(maxSteps)
    const tokens = parseOptionalTokenBudget(maxTokens)
    const concurrency = parseConcurrencyLimit(maxConcurrency)
    const branchLimit = parseBranchLimit(maxBranches)
    if (steps === null) {
      setError('最大步数必须为不小于 0 的整数（留空或填 0 表示不限制）')
      return
    }
    if (tokens === null) {
      setError('Token 预算必须为不小于 0 的整数（留空或填 0 表示不限制）')
      return
    }
    if (concurrency === null) {
      setError('最大并发分支数必须为 1~5 的整数')
      return
    }
    if (branchLimit === null) {
      setError('最大探索分支数必须为 1~12 的整数')
      return
    }
    const safetyPolicy: Record<string, unknown> = {
      ...((engagement.safety_policy ?? {}) as Record<string, unknown>),
    }
    delete safetyPolicy.max_steps
    delete safetyPolicy.max_tokens
    delete safetyPolicy.token_budget
    delete safetyPolicy.note
    delete safetyPolicy.max_concurrency
    delete safetyPolicy.max_branches
    safetyPolicy.max_steps = steps ?? 0
    safetyPolicy.token_budget = tokens
    safetyPolicy.max_concurrency = concurrency
    safetyPolicy.max_branches = branchLimit
    safetyPolicy.max_branches = branchLimit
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
      description="修改任务名称、测试目标与白名单范围、任务指令与规则、运行模式及高级参数；变更会立即保存到控制面。"
      surfaceClassName={surfaceClassName}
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
          label="测试目标与白名单范围（必填）"
          htmlFor="edit-engagement-target"
          hint="系统会自动提取 URL、域名或 IP 生成安全网关放行白名单，并作为 AI 的任务目标"
        >
          <Textarea
            id="edit-engagement-target"
            rows={3}
            value={target}
            onChange={(event) => setTarget(event.target.value)}
            placeholder="输入目标 URL、域名或 IP（可填多个，系统将自动提取为安全网关放行白名单）"
          />
          <ScopeWhitelistPreview
            target={target}
            note={note}
            onUseNoteHosts={(hosts) => {
              setTarget((previous) => appendScopeHosts(previous, hosts))
              setError(null)
            }}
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

        <Field label="任务指令与规则（推荐填写）" htmlFor="edit-engagement-note">
          <Textarea
            id="edit-engagement-note"
            rows={2}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="直接下发给 Agent 的高优先级指令：如重点排查方向、测试账号/Cookie、禁止操作事项等"
          />
        </Field>

        <details className="group rounded-lg bg-slate-50" open>
          <summary className="flex cursor-pointer list-none items-center gap-1.5 px-3 py-2.5 text-xs font-medium text-ink-muted transition-colors hover:text-ink">
            <ChevronRight
              className="size-3.5 shrink-0 transition-transform group-open:rotate-90"
              aria-hidden="true"
            />
            高级配置
            <span className="ml-1 text-[13px] font-normal text-ink-subtle">
              步数上限 / Token 预算 / 并发与分支上限 / 扫描节点条件
            </span>
          </summary>
          <div className="flex flex-col gap-3 border-t border-line px-3 py-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field
                label="最大步数"
                htmlFor="edit-engagement-max-steps"
                hint="留空或填 0 表示不限制"
              >
                <Input
                  id="edit-engagement-max-steps"
                  type="number"
                  min={0}
                  value={maxSteps}
                  onChange={(event) => setMaxSteps(event.target.value)}
                  placeholder="留空或 0（不限制）"
                />
              </Field>
              <Field
                label="Token 预算"
                htmlFor="edit-engagement-max-tokens"
                hint="留空或填 0 表示不限制"
              >
                <Input
                  id="edit-engagement-max-tokens"
                  type="number"
                  min={0}
                  value={maxTokens}
                  onChange={(event) => setMaxTokens(event.target.value)}
                  placeholder="留空或 0（不限制）"
                />
              </Field>
              <Field
                label="最大并发分支数"
                htmlFor="edit-engagement-max-concurrency"
                hint="探索分支并发执行上限（1~5，默认 3）"
              >
                <Input
                  id="edit-engagement-max-concurrency"
                  type="number"
                  min={1}
                  max={5}
                  value={maxConcurrency}
                  onChange={(event) => setMaxConcurrency(event.target.value)}
                  placeholder="默认 3"
                />
              </Field>
              <Field
                label="最大探索分支数"
                htmlFor="edit-engagement-max-branches"
                hint="任务级探索分支硬上限（1~12，默认 8）"
              >
                <Input
                  id="edit-engagement-max-branches"
                  type="number"
                  min={1}
                  max={12}
                  value={maxBranches}
                  onChange={(event) => setMaxBranches(event.target.value)}
                  placeholder="默认 8"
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
