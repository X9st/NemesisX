import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
} from 'react'
import { ArrowUp, AtSign, LoaderCircle, Paperclip, X } from 'lucide-react'

import { Badge } from '@/components/ui/Badge'
import { cn } from '@/components/ui/cn'
import { formatBytes } from '@/lib/format'

export interface CommandMentionOption {
  id: string
  kind: 'asset' | 'finding'
  label: string
  hint?: string
}

interface CommandInputBarProps {
  status: string
  mentions: readonly CommandMentionOption[]
  submitting?: boolean
  disabled?: boolean
  disabledReason?: string
  focusRequest?: number
  onSubmit: (instruction: string, files: File[]) => Promise<boolean>
}

const PLACEHOLDER =
  '向主 Agent 发送指令，调整测试重点或补充背景信息，支持上传附件或输入 @ 引用资产或漏洞...'

const DEFAULT_ATTACHMENT_INSTRUCTION = '请分析所附文件并继续当前任务'
const MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
const ALLOWED_EXTENSIONS = [
  'txt',
  'json',
  'yaml',
  'yml',
  'md',
  'har',
  'png',
  'jpg',
  'jpeg',
  'zip',
  'csv',
  'xml',
  'log',
] as const
const ALLOWED_LABEL = ALLOWED_EXTENSIONS.map((ext) => `.${ext}`).join(' ')
const ACCEPT_ATTR = ALLOWED_EXTENSIONS.map((ext) => `.${ext}`).join(',')
const IMAGE_MIME_EXTENSION: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
}

const KIND_LABEL: Record<CommandMentionOption['kind'], string> = {
  asset: '资产',
  finding: '漏洞',
}

const KIND_TONE: Record<CommandMentionOption['kind'], 'info' | 'danger'> = {
  asset: 'info',
  finding: 'danger',
}

function mentionToken(option: CommandMentionOption): string {
  return `@[${KIND_LABEL[option.kind]}] ${option.label}`
}

function detectMention(
  value: string,
  caret: number,
): { query: string; start: number } | null {
  const prefix = value.slice(0, caret)
  const match = /(?:^|\s)@([^\s@]*)$/.exec(prefix)
  if (!match) {
    return null
  }
  const start = prefix.lastIndexOf('@')
  return { query: match[1] ?? '', start }
}

function fileKey(file: File): string {
  return `${file.name}::${file.size}::${file.lastModified}`
}

function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : ''
}

function validateAttachment(file: File): string | null {
  const ext = extensionOf(file.name)
  if (!(ALLOWED_EXTENSIONS as readonly string[]).includes(ext)) {
    return `不支持的文件类型：${file.name}（支持 ${ALLOWED_LABEL}）`
  }
  if (file.size > MAX_ATTACHMENT_BYTES) {
    return `${file.name} 超过 20 MB 上限`
  }
  return null
}

function normalizePastedFiles(files: readonly File[]): File[] {
  const stamp = Date.now()
  return files.map((file, index) => {
    if (!file.type.startsWith('image/')) {
      return file
    }
    const generic = !file.name || file.name === 'blob' || /^image(\.[a-z0-9]+)?$/i.test(file.name)
    if (!generic) {
      return file
    }
    const ext = IMAGE_MIME_EXTENSION[file.type] ?? (extensionOf(file.name) || 'png')
    const suffix = files.length > 1 ? `-${index + 1}` : ''
    return new File([file], `pasted-${stamp}${suffix}.${ext}`, {
      type: file.type || 'image/png',
      lastModified: file.lastModified,
    })
  })
}

const COMMAND_INPUT_AGENT_NOTE = '将以人工干预节点注入主 Agent 会话'

export function CommandInputBar({
  status,
  mentions,
  submitting = false,
  disabled = false,
  disabledReason,
  focusRequest = 0,
  onSubmit,
}: CommandInputBarProps) {
  const [value, setValue] = useState('')
  const [mention, setMention] = useState<{ query: string; start: number } | null>(null)
  const [activeIndex, setActiveIndex] = useState(0)
  const [files, setFiles] = useState<File[]>([])
  const [fileError, setFileError] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const busyRef = useRef(false)

  useEffect(() => {
    if (focusRequest > 0) {
      inputRef.current?.focus()
    }
  }, [focusRequest])

  useEffect(() => {
    const element = inputRef.current
    if (!element) {
      return
    }
    element.style.height = 'auto'
    const next = Math.min(200, Math.max(44, element.scrollHeight))
    element.style.height = `${next}px`
  }, [value])

  const options = useMemo(() => {
    const query = mention?.query.trim().toLowerCase() ?? ''
    if (!query) {
      return mentions.slice(0, 8)
    }
    return mentions
      .filter((option) =>
        `${KIND_LABEL[option.kind]} ${option.label} ${option.hint ?? ''}`
          .toLowerCase()
          .includes(query),
      )
      .slice(0, 8)
  }, [mention?.query, mentions])

  const updateValue = (next: string, caret: number): void => {
    setValue(next)
    const detected = detectMention(next, caret)
    setMention(detected)
    setActiveIndex(0)
  }

  const focusAtCaret = (caret: number): void => {
    if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(() => {
        inputRef.current?.focus()
        inputRef.current?.setSelectionRange(caret, caret)
      })
    }
  }

  const insertMention = (option: CommandMentionOption): void => {
    if (!mention) {
      return
    }
    const token = mentionToken(option)
    const before = value.slice(0, mention.start)
    const after = value.slice(mention.start + 1 + mention.query.length)
    const next = `${before}${token} ${after}`
    setValue(next)
    setMention(null)
    focusAtCaret(before.length + token.length + 1)
  }

  const insertAtSymbol = (): void => {
    if (disabled || submitting) {
      return
    }
    const element = inputRef.current
    const start = element?.selectionStart ?? value.length
    const end = element?.selectionEnd ?? value.length
    const before = value.slice(0, start)
    const needsSpace = before.length > 0 && !/\s/.test(before.slice(-1)) && !before.endsWith('@')
    const inserted = `${needsSpace ? ' ' : ''}@`
    const next = `${before}${inserted}${value.slice(end)}`
    const caret = before.length + inserted.length
    updateValue(next, caret)
    focusAtCaret(caret)
  }

  const addFiles = (incoming: readonly File[]): void => {
    if (disabled || submitting || incoming.length === 0) {
      return
    }
    const errors: string[] = []
    const seen = new Set(files.map(fileKey))
    const accepted: File[] = []
    for (const file of incoming) {
      const problem = validateAttachment(file)
      if (problem) {
        errors.push(problem)
        continue
      }
      const key = fileKey(file)
      if (seen.has(key)) {
        continue
      }
      seen.add(key)
      accepted.push(file)
    }
    if (accepted.length > 0) {
      setFiles((current) => [...current, ...accepted])
    }
    setFileError(errors.length > 0 ? errors.join('；') : null)
  }

  const removeFile = (key: string): void => {
    setFiles((current) => current.filter((file) => fileKey(file) !== key))
    setFileError(null)
  }

  const onFileInputChange = (event: ChangeEvent<HTMLInputElement>): void => {
    const selected = Array.from(event.target.files ?? [])
    event.target.value = ''
    addFiles(selected)
  }

  const onDrop = (event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault()
    setDragging(false)
    addFiles(Array.from(event.dataTransfer?.files ?? []))
  }

  const onDragOver = (event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault()
    if (!disabled && !submitting) {
      setDragging(true)
    }
  }

  const onPaste = (event: ClipboardEvent<HTMLTextAreaElement>): void => {
    const pasted = Array.from(event.clipboardData?.files ?? [])
    if (pasted.length === 0) {
      return
    }
    event.preventDefault()
    addFiles(normalizePastedFiles(pasted))
  }

  const sendDisabled = disabled || submitting || (!value.trim() && files.length === 0)

  const submit = async (): Promise<void> => {
    if (sendDisabled || busyRef.current) {
      return
    }
    const text = value.trim() || (files.length > 0 ? DEFAULT_ATTACHMENT_INSTRUCTION : '')
    if (!text) {
      return
    }
    busyRef.current = true
    setMention(null)
    try {
      const saved = await onSubmit(text, files)
      if (saved) {
        setValue('')
        setFiles([])
        setFileError(null)
      }
    } finally {
      busyRef.current = false
    }
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (mention) {
      if (event.key === 'Escape') {
        event.preventDefault()
        setMention(null)
        return
      }
      if (options.length > 0 && event.key === 'ArrowDown') {
        event.preventDefault()
        setActiveIndex((index) => (index + 1) % options.length)
        return
      }
      if (options.length > 0 && event.key === 'ArrowUp') {
        event.preventDefault()
        setActiveIndex((index) => (index - 1 + options.length) % options.length)
        return
      }
      if (event.key === 'Enter' && !event.shiftKey && options.length > 0) {
        event.preventDefault()
        const option = options[Math.min(activeIndex, options.length - 1)]
        if (option) {
          insertMention(option)
        }
        return
      }
    }
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void submit()
    }
  }

  const statusHint = disabled
    ? (disabledReason ?? '当前无法发送指令')
    : status === 'DRAFT'
      ? '发送后将携带该指令立即启动任务'
      : status === 'FAILED' || status === 'CANCELLED'
        ? '发送后将携带该指令从最近检查点重试任务'
        : status === 'PAUSED'
          ? '发送后将携带该指令继续执行任务'
          : status === 'COMPLETED'
            ? '发送后将携带该指令唤醒任务继续执行'
            : '支持拖拽或粘贴上传附件，输入 @ 引用资产或漏洞'

  const stateBadge =
    status === 'DRAFT'
      ? '草稿任务'
      : status === 'FAILED' || status === 'CANCELLED'
        ? '带新指令重试'
        : status === 'PAUSED'
          ? '带新指令继续'
          : status === 'COMPLETED'
            ? '唤醒并继续'
            : COMMAND_INPUT_AGENT_NOTE

  return (
    <div
      data-testid="command-input-bar"
      className="shrink-0 border-t border-slate-200/70 bg-white px-3 pt-2 pb-3"
      title={disabled ? disabledReason : undefined}
    >
      <div
        data-testid="command-input-box"
        onDragOver={onDragOver}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          'relative flex min-h-[104px] w-full flex-col rounded-xl border bg-white px-3 pt-2.5 pb-2 transition-colors duration-150',
          dragging
            ? 'border-slate-400 bg-slate-50 ring-2 ring-slate-200'
            : 'border-slate-200 focus-within:border-slate-400',
          disabled && 'opacity-70',
        )}
      >
        {mention ? (
          <div
            role="listbox"
            aria-label="引用资产或漏洞"
            className="absolute bottom-full left-2 z-30 mb-1.5 w-full max-w-md overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg"
          >
            <p className="flex items-center gap-1.5 border-b border-slate-200 px-2.5 py-1.5 text-[12px] text-slate-600">
              <AtSign className="size-3" aria-hidden="true" />
              选择要引用的资产或漏洞
            </p>
            {options.length === 0 ? (
              <p className="px-2.5 py-2.5 text-[13px] text-slate-600">
                没有匹配的资产或漏洞
              </p>
            ) : (
              <ul className="max-h-56 overflow-y-auto py-1">
                {options.map((option, index) => (
                  <li key={option.id}>
                    <button
                      type="button"
                      role="option"
                      aria-selected={index === activeIndex}
                      onMouseDown={(event) => event.preventDefault()}
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={() => insertMention(option)}
                      className={cn(
                        'flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[13px] transition-colors duration-150',
                        index === activeIndex
                          ? 'bg-slate-100 text-slate-900'
                          : 'text-slate-800 hover:bg-slate-50 hover:text-slate-900',
                      )}
                    >
                      <Badge
                        tone={KIND_TONE[option.kind]}
                        className="shrink-0 px-1.5 py-0 text-[12px]"
                      >
                        {KIND_LABEL[option.kind]}
                      </Badge>
                      <span className="min-w-0 flex-1 truncate">{option.label}</span>
                      {option.hint ? (
                        <span className="shrink-0 truncate text-[12px] text-slate-600">
                          {option.hint}
                        </span>
                      ) : null}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : null}

        {files.length > 0 ? (
          <ul aria-label="待上传附件" className="mb-1.5 flex flex-wrap gap-1.5">
            {files.map((file) => {
              const key = fileKey(file)
              return (
                <li
                  key={key}
                  data-testid="pending-attachment"
                  className="inline-flex max-w-[240px] items-center gap-1.5 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[12px] text-slate-700"
                >
                  <Paperclip className="size-3 shrink-0 text-slate-500" aria-hidden="true" />
                  <span className="min-w-0 truncate" title={file.name}>
                    {file.name}
                  </span>
                  <span className="shrink-0 text-slate-400 tabular-nums">
                    {formatBytes(file.size)}
                  </span>
                  <button
                    type="button"
                    aria-label={`移除附件 ${file.name}`}
                    title="移除附件"
                    disabled={submitting}
                    onClick={() => removeFile(key)}
                    className="flex size-4 shrink-0 items-center justify-center rounded text-slate-500 transition-colors duration-150 hover:bg-slate-200 hover:text-slate-800 disabled:cursor-not-allowed"
                  >
                    <X className="size-3" aria-hidden="true" />
                  </button>
                </li>
              )
            })}
          </ul>
        ) : null}

        {fileError ? (
          <p
            role="alert"
            className="mb-1.5 rounded-md bg-red-50 px-2 py-1 text-[12px] leading-snug text-red-600"
          >
            {fileError}
          </p>
        ) : null}

        <textarea
          ref={inputRef}
          rows={1}
          value={value}
          disabled={disabled}
          aria-label="任务指挥输入框"
          placeholder={PLACEHOLDER}
          onChange={(event) =>
            updateValue(event.target.value, event.target.selectionStart ?? event.target.value.length)
          }
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          className="max-h-[200px] min-h-[44px] w-full flex-1 resize-none bg-transparent text-[13px] leading-relaxed text-slate-900 placeholder:text-slate-500 focus:outline-none disabled:cursor-not-allowed"
        />

        <div className="mt-1.5 flex items-center gap-1.5">
          <input
            ref={fileInputRef}
            data-testid="attachment-file-input"
            type="file"
            multiple
            accept={ACCEPT_ATTR}
            className="hidden"
            aria-label="选择附件文件"
            tabIndex={-1}
            onChange={onFileInputChange}
          />
          <button
            type="button"
            aria-label="上传附件"
            title={`上传附件（支持 ${ALLOWED_LABEL}，单个最大 20 MB，可拖拽或粘贴）`}
            disabled={disabled || submitting}
            onClick={() => {
              if (!disabled && !submitting) {
                fileInputRef.current?.click()
              }
            }}
            className="flex size-7 items-center justify-center rounded-md text-slate-600 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Paperclip className="size-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label="引用资产或漏洞"
            title="引用资产或漏洞（输入 @）"
            disabled={disabled || submitting}
            onClick={insertAtSymbol}
            className="flex size-7 items-center justify-center rounded-md text-slate-600 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <AtSign className="size-4" aria-hidden="true" />
          </button>
          <span className="ml-auto hidden text-[12px] whitespace-nowrap text-slate-500 sm:inline">
            Enter 发送 · Shift+Enter 换行
          </span>
          <button
            type="button"
            aria-label="发送指令"
            title="发送指令（Enter）"
            disabled={sendDisabled}
            onClick={() => void submit()}
            className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-white transition-colors duration-150 hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
          >
            {submitting ? (
              <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
            ) : (
              <ArrowUp className="size-4" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>

      <div className="mt-1.5 flex w-full items-center justify-between gap-2 px-1 text-[12px] text-slate-600">
        <span className="min-w-0 truncate">{statusHint}</span>
        <span className="hidden shrink-0 sm:inline">{stateBadge}</span>
      </div>
    </div>
  )
}
