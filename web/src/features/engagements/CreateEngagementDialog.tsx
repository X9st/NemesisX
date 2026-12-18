import { useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { createEngagement } from '@/api/engagements'
import type { EngagementCreate, EngagementOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select, Textarea } from '@/components/ui/Field'
import { Modal } from '@/components/ui/Modal'
import { Notice } from '@/components/ui/Notice'
import { errorMessage } from '@/lib/errors'
import type { OperationMode } from '@/lib/enums'
import { toast } from '@/stores/toastStore'

interface CreateEngagementDialogProps {
  open: boolean
  workspaceId: string
  onClose: () => void
  onCreated?: (engagement: EngagementOut) => void
}

export function parseKeyValueLines(text: string): Record<string, string> | null {
  const result: Record<string, string> = {}
  for (const rawLine of text.split('\n')) {
    const line = rawLine.trim()
    if (!line) {
      continue
    }
    const index = line.indexOf('=')
    if (index <= 0) {
      return null
    }
    const key = line.slice(0, index).trim()
    const value = line.slice(index + 1).trim()
    if (!key) {
      return null
    }
    result[key] = value
  }
  return result
}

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

export function CreateEngagementDialog({
  open,
  workspaceId,
  onClose,
  onCreated,
}: CreateEngagementDialogProps) {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [operationMode, setOperationMode] = useState<OperationMode>('READ_ONLY')
  const [maxSteps, setMaxSteps] = useState('')
  const [maxTokens, setMaxTokens] = useState('')
  const [runnerSelector, setRunnerSelector] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const reset = (): void => {
    setName('')
    setDescription('')
    setOperationMode('READ_ONLY')
    setMaxSteps('')
    setMaxTokens('')
    setRunnerSelector('')
    setError(null)
  }

  const close = (): void => {
    reset()
    onClose()
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    setError(null)
    if (!name.trim()) {
      setError('请输入战役名称')
      return
    }
    const selector = parseKeyValueLines(runnerSelector)
    if (selector === null) {
      setError('Runner 选择器格式错误，每行需为 key=value')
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
    const safetyPolicy: Record<string, unknown> = {}
    if (steps !== undefined) {
      safetyPolicy.max_steps = steps
    }
    if (tokens !== undefined) {
      safetyPolicy.max_tokens = tokens
    }
    const body: EngagementCreate = {
      name: name.trim(),
      description: description.trim() ? description.trim() : null,
      operation_mode: operationMode,
      runner_selector: selector,
      safety_policy: safetyPolicy,
    }
    setPending(true)
    try {
      const created = await createEngagement(workspaceId, body)
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      toast.success(`战役「${created.name}」已创建`)
      reset()
      onCreated?.(created)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '创建战役失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <Modal
      open={open}
      title="新建评估战役"
      onClose={close}
      footer={
        <>
          <Button onClick={close}>取消</Button>
          <Button
            variant="primary"
            type="submit"
            form="create-engagement-form"
            loading={pending}
          >
            创建战役
          </Button>
        </>
      }
    >
      <form id="create-engagement-form" onSubmit={onSubmit} className="flex flex-col gap-3" noValidate>
        <Field label="战役名称" htmlFor="engagement-name">
          <Input
            id="engagement-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：example.com 灰盒评估"
            autoFocus
          />
        </Field>
        <Field label="描述" htmlFor="engagement-description">
          <Textarea
            id="engagement-description"
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="评估目标、授权范围与备注（可选）"
          />
        </Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field
            label="运行模式"
            htmlFor="engagement-mode"
            hint={operationMode === 'ACTIVE_VERIFY' ? '允许写入类请求，需二次确认' : '仅放行只读请求'}
          >
            <Select
              id="engagement-mode"
              value={operationMode}
              onChange={(event) => setOperationMode(event.target.value as OperationMode)}
            >
              <option value="READ_ONLY">READ_ONLY · 只读</option>
              <option value="ACTIVE_VERIFY">ACTIVE_VERIFY · 主动验证</option>
            </Select>
          </Field>
          <Field label="最大步数" htmlFor="engagement-max-steps" hint="防死循环刹车（可选）">
            <Input
              id="engagement-max-steps"
              type="number"
              min={1}
              value={maxSteps}
              onChange={(event) => setMaxSteps(event.target.value)}
              placeholder="例如 80"
            />
          </Field>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="最大 Token 数" htmlFor="engagement-max-tokens" hint="预算上限（可选）">
            <Input
              id="engagement-max-tokens"
              type="number"
              min={1}
              value={maxTokens}
              onChange={(event) => setMaxTokens(event.target.value)}
              placeholder="例如 500000"
            />
          </Field>
          <Field label="Runner 选择器" htmlFor="engagement-runner-selector" hint="每行 key=value">
            <Textarea
              id="engagement-runner-selector"
              rows={2}
              value={runnerSelector}
              onChange={(event) => setRunnerSelector(event.target.value)}
              placeholder={'region=cn-shenzhen\nsandbox=docker'}
            />
          </Field>
        </div>
        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </Modal>
  )
}
