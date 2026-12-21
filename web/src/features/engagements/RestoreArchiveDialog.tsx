import { useRef, useState, type ChangeEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Upload } from 'lucide-react'

import { restoreEngagementArchive } from '@/api/engagements'
import type { RestoreResult } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Notice } from '@/components/ui/Notice'
import { ShortId } from '@/components/ui/ShortId'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface RestoreArchiveDialogProps {
  open: boolean
  workspaceId: string
  surfaceClassName?: string
  onClose: () => void
}

export function RestoreArchiveDialog({ open, workspaceId, surfaceClassName, onClose }: RestoreArchiveDialogProps) {
  const queryClient = useQueryClient()
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState<RestoreResult | null>(null)

  const close = (): void => {
    setFile(null)
    setError(null)
    setResult(null)
    onClose()
  }

  const onFileChange = (event: ChangeEvent<HTMLInputElement>): void => {
    const selected = event.target.files?.[0] ?? null
    setFile(selected)
    setError(null)
    setResult(null)
  }

  const onRestore = async (): Promise<void> => {
    if (!file) {
      setError('请选择 .nmx 任务包文件')
      return
    }
    setPending(true)
    setError(null)
    try {
      const restored = await restoreEngagementArchive(workspaceId, file)
      setResult(restored)
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['overview', workspaceId] })
      toast.success(`任务包导入完成：${restored.name}`)
    } catch (err) {
      setError(errorMessage(err, '导入任务包失败'))
    } finally {
      setPending(false)
    }
  }

  return (
    <SlideDrawer
      open={open}
      title="导入 .nmx 任务包"
      description="导入后会在当前工作空间创建一个新的渗透任务，凭证与敏感请求头已自动脱敏。"
      surfaceClassName={surfaceClassName}
      onClose={close}
      footer={
        <>
          <Button onClick={close}>关闭</Button>
          <Button
            variant="primary"
            onClick={() => void onRestore()}
            loading={pending}
            icon={<Upload className="size-3.5" aria-hidden="true" />}
          >
            上传并导入
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Notice tone="info">
          任务包会在当前工作空间内创建一个新的渗透任务，包含检查点、漏洞、复测脚本与漏洞证据（凭证与敏感请求头已脱敏）。
        </Notice>
        <Field label="任务包文件（.nmx / ZIP 压缩包）" htmlFor="restore-archive-file">
          <input
            ref={inputRef}
            id="restore-archive-file"
            type="file"
            accept=".nmx,application/zip"
            onChange={onFileChange}
            className="block w-full cursor-pointer rounded-lg bg-slate-50 px-2.5 py-1.5 text-xs text-ink-muted file:mr-3 file:cursor-pointer file:rounded file:border-0 file:bg-panel-raised file:px-2.5 file:py-1 file:text-xs file:text-ink"
          />
        </Field>
        {file ? (
          <p className="text-[13px] text-ink-subtle">
            已选择：{file.name}（{Math.max(1, Math.round(file.size / 1024))} KB）
          </p>
        ) : null}
        {error ? <Notice tone="danger">{error}</Notice> : null}
        {result ? (
          <div className="rounded-md border border-ok/30 bg-ok/10 p-3 text-xs text-ok">
            <p className="font-medium">导入完成：{result.name}</p>
            <p className="mt-1 text-[13px] text-ink-muted">
              任务 <ShortId id={result.engagement_id} label="任务 ID" /> · 资产 {result.assets} · 检查点 {result.checkpoints} · 漏洞{' '}
              {result.findings} · 脚本 {result.playbooks} · 证据 {result.evidence_capsules} · AI 助手提问{' '}
              {result.side_questions} · 复测 {result.retests} · 附件 {result.blobs}
            </p>
          </div>
        ) : null}
      </div>
    </SlideDrawer>
  )
}
