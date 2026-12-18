import { useState } from 'react'
import { Check, Copy } from 'lucide-react'

import { cn } from '@/components/ui/cn'

interface JsonBlockProps {
  value: unknown
  className?: string
  maxHeightClass?: string
  copyable?: boolean
}

export function JsonBlock({
  value,
  className,
  maxHeightClass = 'max-h-72',
  copyable = false,
}: JsonBlockProps) {
  const [copied, setCopied] = useState(false)
  const text = JSON.stringify(value, null, 2) ?? 'null'

  const copy = (): void => {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      void navigator.clipboard.writeText(text).then(() => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1_500)
      })
    }
  }

  return (
    <div className={cn('relative rounded-md border border-line bg-canvas', className)}>
      {copyable ? (
        <button
          type="button"
          onClick={copy}
          aria-label="复制 JSON"
          className="absolute top-1.5 right-1.5 flex size-6 items-center justify-center rounded border border-line bg-panel text-ink-muted transition-colors duration-150 hover:text-ink"
        >
          {copied ? (
            <Check className="size-3" aria-hidden="true" />
          ) : (
            <Copy className="size-3" aria-hidden="true" />
          )}
        </button>
      ) : null}
      <pre
        className={cn(
          'overflow-auto p-3 pr-8 font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-all text-ink-muted',
          maxHeightClass,
        )}
      >
        {text}
      </pre>
    </div>
  )
}
