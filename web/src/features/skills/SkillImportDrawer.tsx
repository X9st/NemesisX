import { useEffect, useRef, useState, type DragEvent, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { FileArchive, FileText, Upload } from 'lucide-react'

import { importSkill } from '@/api/extensions'
import { Button } from '@/components/ui/Button'
import { Notice } from '@/components/ui/Notice'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { cn } from '@/components/ui/cn'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface SkillImportDrawerProps {
  open: boolean
  workspaceId: string
  onClose: () => void
}

const MAX_UPLOAD_BYTES = 2 * 1024 * 1024

function isSupportedFile(file: File): boolean {
  const lower = file.name.toLowerCase()
  return lower.endsWith('.md') || lower.endsWith('.markdown') || lower.endsWith('.zip')
}

function formatSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function SkillImportDrawer({ open, workspaceId, onClose }: SkillImportDrawerProps) {
  const queryClient = useQueryClient()
  const inputRef = useRef<HTMLInputElement | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (open) {
      setFile(null)
      setDragging(false)
      setError(null)
    }
  }, [open])

  const close = (): void => {
    if (!pending) {
      setError(null)
      onClose()
    }
  }

  const acceptFile = (candidate: File | null | undefined): void => {
    setError(null)
    if (!candidate) {
      return
    }
    if (!isSupportedFile(candidate)) {
      setError('仅支持 .md 或 .zip 格式的技能文件')
      return
    }
    if (candidate.size > MAX_UPLOAD_BYTES) {
      setError('技能文件不能超过 2 MB')
      return
    }
    setFile(candidate)
  }

  const onDrop = (event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault()
    setDragging(false)
    acceptFile(event.dataTransfer.files[0])
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    if (!file) {
      setError('请先选择或拖入 .md / .zip 技能文件')
      return
    }
    setError(null)
    setPending(true)
    try {
      const created = await importSkill(workspaceId, file)
      await queryClient.invalidateQueries({ queryKey: ['skills', workspaceId] })
      toast.success(`已导入技能「${created.name}」`)
      onClose()
    } catch (err) {
      setError(errorMessage(err, '导入技能失败'))
    } finally {
      setPending(false)
    }
  }

  const isZip = file?.name.toLowerCase().endsWith('.zip') ?? false

  return (
    <SlideDrawer
      open={open}
      title="导入技能"
      description="支持上传单个 Markdown 技能文件（解析 YAML Frontmatter）或 ZIP 技能包（提取 SKILL.md 与参考文件摘要）。"
      onClose={close}
      footer={
        <>
          <Button onClick={close} disabled={pending}>
            取消
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="skill-import-form"
            loading={pending}
            icon={<Upload className="size-3.5" aria-hidden="true" />}
          >
            开始导入
          </Button>
        </>
      }
    >
      <form id="skill-import-form" onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
        <div
          onDragOver={(event) => {
            event.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            'flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-5 py-8 text-center transition-colors duration-150',
            dragging
              ? 'border-accent bg-accent-soft/60'
              : 'border-line-strong bg-canvas hover:border-accent/60',
          )}
        >
          <span className="flex size-11 items-center justify-center rounded-lg bg-panel-raised text-accent">
            {isZip ? (
              <FileArchive className="size-5" aria-hidden="true" />
            ) : (
              <FileText className="size-5" aria-hidden="true" />
            )}
          </span>
          <p className="text-sm font-semibold text-ink">拖拽技能文件到此处</p>
          <p className="max-w-sm text-[13px] leading-relaxed text-ink-muted">
            支持 .md 单个技能或 .zip 技能包，单个文件不超过 2 MB
          </p>
          <input
            ref={inputRef}
            id="skill-import-file"
            aria-label="选择技能文件"
            type="file"
            accept=".md,.markdown,.zip"
            className="sr-only"
            onChange={(event) => {
              acceptFile(event.target.files?.[0])
              event.target.value = ''
            }}
          />
          <Button
            size="sm"
            variant="secondary"
            onClick={() => inputRef.current?.click()}
            icon={<Upload className="size-3.5" aria-hidden="true" />}
          >
            选择文件
          </Button>
        </div>

        {file ? (
          <div className="flex items-center gap-3 rounded-lg border border-line bg-panel-raised px-3 py-2.5">
            {isZip ? (
              <FileArchive className="size-4 shrink-0 text-accent" aria-hidden="true" />
            ) : (
              <FileText className="size-4 shrink-0 text-accent" aria-hidden="true" />
            )}
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-ink">{file.name}</p>
              <p className="mt-0.5 font-mono text-[12px] text-ink-subtle">
                {formatSize(file.size)}
              </p>
            </div>
            <Button size="sm" variant="ghost" onClick={() => setFile(null)} disabled={pending}>
              移除
            </Button>
          </div>
        ) : null}

        <div className="rounded-lg border border-line bg-canvas/60 px-3 py-3 text-[13px] leading-relaxed text-ink-muted">
          <p className="font-medium text-ink">格式说明</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-4">
            <li>
              Markdown 顶部 `---` 包裹的 YAML Frontmatter 可声明 name、description、tags；
              未声明名称时使用文件名。
            </li>
            <li>
              ZIP 技能包会在根目录或一级目录中查找 SKILL.md，并自动附带其余参考文件的摘要。
            </li>
            <li>自动拒绝包含路径穿越、符号链接或超限内容的压缩包。</li>
          </ul>
        </div>

        {error ? <Notice tone="danger">{error}</Notice> : null}
      </form>
    </SlideDrawer>
  )
}
