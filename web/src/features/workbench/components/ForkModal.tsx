import { useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { GitFork, Plus, Trash } from 'lucide-react'

import { forkCheckpoint } from '@/api/engagements'
import type { CheckpointOut, ForkRequest, ForkResponse } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input, Textarea } from '@/components/ui/Field'
import { Modal } from '@/components/ui/Modal'
import { Notice } from '@/components/ui/Notice'
import { errorMessage } from '@/lib/errors'
import { shortId } from '@/lib/format'
import { toast } from '@/stores/toastStore'

interface HeaderRow {
  id: number
  key: string
  value: string
}

interface ForkModalProps {
  open: boolean
  engagementId: string
  checkpoint: CheckpointOut | null
  status: string
  onClose: () => void
  onForked?: (response: ForkResponse) => void
}

let rowCounter = 0

export function ForkModal({
  open,
  engagementId,
  checkpoint,
  status,
  onClose,
  onForked,
}: ForkModalProps) {
  const queryClient = useQueryClient()
  const [branchName, setBranchName] = useState('')
  const [instruction, setInstruction] = useState('')
  const [rows, setRows] = useState<HeaderRow[]>([{ id: 0, key: '', value: '' }])
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const reset = (): void => {
    setBranchName('')
    setInstruction('')
    setRows([{ id: 0, key: '', value: '' }])
    setError(null)
  }

  const close = (): void => {
    reset()
    onClose()
  }

  const addRow = (): void => {
    rowCounter += 1
    setRows((current) => [...current, { id: rowCounter, key: '', value: '' }])
  }

  const updateRow = (id: number, patch: Partial<HeaderRow>): void => {
    setRows((current) => current.map((row) => (row.id === id ? { ...row, ...patch } : row)))
  }

  const removeRow = (id: number): void => {
    setRows((current) => (current.length <= 1 ? current : current.filter((row) => row.id !== id)))
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!checkpoint) {
      return
    }
    setError(null)
    const headers: Record<string, string> = {}
    for (const row of rows) {
      const key = row.key.trim()
      if (key) {
        headers[key] = row.value
      }
    }
    const body: ForkRequest = {}
    if (branchName.trim()) {
      body.branch_name = branchName.trim()
    }
    if (instruction.trim()) {
      body.instruction_override = instruction.trim()
    }
    if (Object.keys(headers).length > 0) {
      body.injected_headers = headers
    }
    setPending(true)
    try {
      const response = await forkCheckpoint(engagementId, checkpoint.id, body)
      await queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
      toast.success(`已从检查点 ${shortId(checkpoint.id)} 创建分支 ${response.branch_name}`)
      reset()
      onForked?.(response)
      onClose()
    } catch (err) {
      setError(errorMessage(err, 'Fork 分支失败'))
    } finally {
      setPending(false)
    }
  }

  const isRunning = status === 'RUNNING'

  return (
    <Modal
      open={open}
      title="从检查点 Fork 新分支"
      onClose={close}
      footer={
        <>
          <Button onClick={close}>取消</Button>
          <Button
            variant="primary"
            type="submit"
            form="fork-branch-form"
            loading={pending}
            icon={<GitFork className="size-3.5" aria-hidden="true" />}
          >
            创建分支
          </Button>
        </>
      }
    >
      <form id="fork-branch-form" onSubmit={onSubmit} className="flex flex-col gap-3" noValidate>
        <div className="rounded-md border border-line bg-panel-raised px-3 py-2 font-mono text-[11px] text-ink-muted">
          父检查点：{checkpoint ? shortId(checkpoint.id, 12) : '—'} · 类型{' '}
          {checkpoint?.node_type ?? '—'} · 分支 {checkpoint?.branch_name ?? '—'}
        </div>

        {!isRunning ? (
          <Notice tone="info">
            当前战役状态为 {status}。分支会在战役进入 RUNNING 状态后被调度执行。
          </Notice>
        ) : null}

        <Field label="新分支名称" htmlFor="fork-branch-name" hint="留空则由控制面自动生成">
          <Input
            id="fork-branch-name"
            value={branchName}
            onChange={(event) => setBranchName(event.target.value)}
            placeholder="例如：bypass-waf-attempt"
          />
        </Field>

        <Field
          label="覆盖指令（instruction_override）"
          htmlFor="fork-instruction"
          hint="注入给 AI 的额外专家提示，例如：尝试用大小写绕过 WAF"
        >
          <Textarea
            id="fork-instruction"
            rows={3}
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
            placeholder="描述你希望新分支尝试的不同策略…"
          />
        </Field>

        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink-muted">临时注入请求头（injected_headers）</span>
            <Button size="sm" variant="ghost" icon={<Plus className="size-3" aria-hidden="true" />} onClick={addRow}>
              添加
            </Button>
          </div>
          <div className="flex flex-col gap-1.5">
            {rows.map((row, index) => (
              <div key={row.id} className="flex items-center gap-1.5">
                <Input
                  aria-label={`请求头名称 ${index + 1}`}
                  value={row.key}
                  onChange={(event) => updateRow(row.id, { key: event.target.value })}
                  placeholder="Cookie"
                  className="font-mono"
                />
                <Input
                  aria-label={`请求头值 ${index + 1}`}
                  value={row.value}
                  onChange={(event) => updateRow(row.id, { value: event.target.value })}
                  placeholder="session=..."
                  className="font-mono"
                />
                <button
                  type="button"
                  onClick={() => removeRow(row.id)}
                  aria-label={`删除请求头 ${index + 1}`}
                  disabled={rows.length <= 1}
                  className="flex size-8 shrink-0 items-center justify-center rounded-md text-ink-subtle transition-colors duration-150 hover:bg-panel-raised hover:text-danger disabled:opacity-40"
                >
                  <Trash className="size-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
          <p className="text-[11px] text-ink-subtle">
            注入的请求头仅作用于该分支后续的工具调用，并会记录在检查点中。
          </p>
        </div>

        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </Modal>
  )
}
