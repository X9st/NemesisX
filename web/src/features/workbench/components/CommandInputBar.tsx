import { useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { AtSign, Send } from 'lucide-react'

import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { cn } from '@/components/ui/cn'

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
  onSubmit: (instruction: string) => Promise<boolean>
}

const PLACEHOLDER =
  '向当前任务发送指令，调整测试重点或补充背景信息（支持输入 @ 引用资产或漏洞）...'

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

export function CommandInputBar({
  status,
  mentions,
  submitting = false,
  disabled = false,
  disabledReason,
  onSubmit,
}: CommandInputBarProps) {
  const [value, setValue] = useState('')
  const [mention, setMention] = useState<{ query: string; start: number } | null>(null)
  const [activeIndex, setActiveIndex] = useState(0)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const busyRef = useRef(false)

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
    const caret = before.length + token.length + 1
    if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(() => {
        inputRef.current?.focus()
        inputRef.current?.setSelectionRange(caret, caret)
      })
    }
  }

  const submit = async (): Promise<void> => {
    const text = value.trim()
    if (!text || disabled || submitting || busyRef.current) {
      return
    }
    busyRef.current = true
    setMention(null)
    try {
      const saved = await onSubmit(text)
      if (saved) {
        setValue('')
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

  return (
    <div
      data-testid="command-input-bar"
      className="shrink-0 border-t border-slate-200/70 bg-white px-3 py-2.5"
      title={disabled ? disabledReason : undefined}
    >
      <div className="relative mx-auto flex max-w-4xl items-end gap-2">
        {mention ? (
          <div
            role="listbox"
            aria-label="引用资产或漏洞"
            className="absolute bottom-full left-0 z-30 mb-1.5 w-full max-w-md overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg"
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
          className="min-h-[42px] min-w-0 flex-1 resize-none rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[13px] leading-relaxed text-slate-900 transition-colors duration-150 placeholder:text-slate-600 hover:border-slate-300 focus:border-slate-400 focus:bg-white focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
        />
        <Button
          variant="dark"
          size="sm"
          className="h-[42px]! px-3.5!"
          loading={submitting}
          disabled={disabled || !value.trim()}
          aria-label="发送指令"
          icon={<Send className="size-3.5" aria-hidden="true" />}
          onClick={() => void submit()}
        >
          发送
        </Button>
      </div>
      <div className="mx-auto mt-1.5 flex max-w-4xl items-center justify-between gap-2 px-1 text-[12px] text-slate-600">
        <span>
          {disabled
            ? (disabledReason ?? '当前无法发送指令')
            : status === 'DRAFT'
              ? '发送后将携带该指令立即启动任务'
              : status === 'FAILED' || status === 'CANCELLED'
                ? '发送后将携带该指令从最近检查点重试任务 · Enter 发送'
                : status === 'PAUSED'
                  ? '发送后将携带该指令继续执行任务 · Enter 发送'
                  : status === 'COMPLETED'
                    ? '发送后将携带该指令唤醒任务继续执行 · Enter 发送'
                    : 'Enter 发送 · Shift+Enter 换行 · 输入 @ 引用资产或漏洞'}
        </span>
        <span className="hidden sm:inline">
          {status === 'DRAFT'
            ? '草稿任务'
            : status === 'FAILED' || status === 'CANCELLED'
              ? '带新指令重试'
              : status === 'PAUSED'
                ? '带新指令继续'
                : status === 'COMPLETED'
                  ? '唤醒并继续'
                  : '将以人工干预节点注入当前探索路径'}
        </span>
      </div>
    </div>
  )
}
