import { useEffect, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Save } from 'lucide-react'

import { updateRunner } from '@/api/runners'
import type { RunnerOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field, Input } from '@/components/ui/Field'
import {
  KeyValueEditor,
  createKeyValueRow,
  keyValueRowsToRecord,
  type KeyValueRow,
} from '@/components/ui/KeyValueEditor'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface RunnerEditDrawerProps {
  open: boolean
  workspaceId: string
  runner: RunnerOut | null
  onClose: () => void
  onSaved?: (runner: RunnerOut) => void
}

export function RunnerEditDrawer({
  open,
  workspaceId,
  runner,
  onClose,
  onSaved,
}: RunnerEditDrawerProps) {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [rows, setRows] = useState<KeyValueRow[]>([createKeyValueRow()])
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!open || !runner) {
      return
    }
    setName(runner.name)
    const entries = Object.entries(runner.labels ?? {})
    setRows(
      entries.length > 0
        ? entries.map(([key, value]) => createKeyValueRow(key, String(value)))
        : [createKeyValueRow()],
    )
    setError(null)
  }, [open, runner])

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!runner) {
      return
    }
    setError(null)
    if (!name.trim()) {
      setError('请输入节点名称')
      return
    }
    setPending(true)
    try {
      const updated = await updateRunner(runner.id, {
        name: name.trim(),
        labels: keyValueRowsToRecord(rows),
      })
      await queryClient.invalidateQueries({ queryKey: ['runners', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      toast.success(`扫描节点「${updated.name}」已更新`)
      onSaved?.(updated)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '更新扫描节点失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title="编辑扫描节点"
      description="修改节点备注名与标签；标签用于新建渗透任务时的节点调度条件匹配，保存后立即生效。"
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="runner-edit-form"
            loading={pending}
            icon={<Save className="size-3.5" aria-hidden="true" />}
          >
            保存更改
          </Button>
        </>
      }
    >
      <form id="runner-edit-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <Field label="节点名称" htmlFor="runner-edit-name" hint="用于在列表与任务配置中识别节点">
          <Input
            id="runner-edit-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：内网扫描节点-01"
            autoFocus
          />
        </Field>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-ink-muted">节点标签</span>
          <p className="text-[13px] text-ink-subtle">
            标签采用键值对形式，例如 zone=intranet、cap=docker；清空所有标签后节点不带任何标签。
          </p>
          <KeyValueEditor
            rows={rows}
            onChange={setRows}
            keyPlaceholder="标签名，如 zone"
            valuePlaceholder="标签值，如 intranet"
            addLabel="添加标签"
            emptyText="未设置标签，任务调度不会按标签匹配到此节点。"
          />
        </div>
        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
