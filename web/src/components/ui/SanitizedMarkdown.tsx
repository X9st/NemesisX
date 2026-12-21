import { useState } from 'react'
import { Check, Copy } from 'lucide-react'

import { renderMarkdown, splitMarkdownSegments } from '@/lib/markdown'
import { cn } from '@/components/ui/cn'

interface SanitizedMarkdownProps {
  markdown: string | null | undefined
  className?: string
  emptyText?: string
  copyableCode?: boolean
}

function CodeBlock({ code, language }: { code: string; language?: string }) {
  const [copied, setCopied] = useState(false)

  const copy = (): void => {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      void navigator.clipboard.writeText(code).then(() => {
        setCopied(true)
        window.setTimeout(() => setCopied(false), 1_500)
      })
    }
  }

  return (
    <div className="md-code-block relative" data-testid="markdown-code-block">
      <button
        type="button"
        onClick={copy}
        aria-label={copied ? '已复制代码' : '复制代码'}
        title="复制代码"
        className="absolute top-2 right-2 z-10 inline-flex items-center gap-1 rounded-md border border-line bg-panel px-1.5 py-0.5 text-[12px] text-ink-subtle transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
      >
        {copied ? (
          <Check className="size-3" aria-hidden="true" />
        ) : (
          <Copy className="size-3" aria-hidden="true" />
        )}
        {copied ? '已复制' : '复制'}
      </button>
      <pre>
        <code data-language={language || undefined}>{code}</code>
      </pre>
    </div>
  )
}

/**
 * Renders Markdown through the hand-written renderer + DOMPurify.
 * With `copyableCode`, fenced code blocks render as React nodes with a
 * one-click copy button (raw request / curl / scripts).
 */
export function SanitizedMarkdown({
  markdown,
  className,
  emptyText = '暂无内容',
  copyableCode = false,
}: SanitizedMarkdownProps) {
  const html = renderMarkdown(markdown)
  if (!html) {
    return <p className="text-xs text-ink-subtle">{emptyText}</p>
  }
  if (!copyableCode) {
    return (
      <div
        className={cn('md-body text-xs leading-relaxed', className ?? 'text-ink-muted')}
        dangerouslySetInnerHTML={{ __html: html }}
      />
    )
  }
  const segments = splitMarkdownSegments(markdown ?? '')
  if (!segments.some((segment) => segment.type === 'code')) {
    return (
      <div
        className={cn('md-body text-xs leading-relaxed', className ?? 'text-ink-muted')}
        dangerouslySetInnerHTML={{ __html: html }}
      />
    )
  }
  return (
    <div className={cn('md-body text-xs leading-relaxed', className ?? 'text-ink-muted')}>
      {segments.map((segment, index) =>
        segment.type === 'code' ? (
          <CodeBlock key={index} code={segment.content} language={segment.language} />
        ) : (
          <div
            key={index}
            dangerouslySetInnerHTML={{ __html: renderMarkdown(segment.content) }}
          />
        ),
      )}
    </div>
  )
}
