import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import { Check, Copy } from 'lucide-react'

import { cn } from '@/components/ui/cn'
import { shortId } from '@/lib/format'

export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // Fall through to the legacy execCommand path below.
  }
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(area)
    return ok
  } catch {
    return false
  }
}

interface ShortIdProps {
  id: string | null | undefined
  length?: number
  label?: string
  className?: string
}

/** Displays an abbreviated identifier (default 8 chars) with click-to-copy. */
export function ShortId({ id, length = 8, label = 'ID', className }: ShortIdProps) {
  const [copied, setCopied] = useState(false)

  if (!id) {
    return <span className={cn('font-mono text-ink-subtle', className)}>—</span>
  }

  const onCopy = async (event: ReactMouseEvent<HTMLButtonElement>): Promise<void> => {
    event.preventDefault()
    event.stopPropagation()
    const ok = await copyToClipboard(id)
    if (ok) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }
  }

  return (
    <button
      type="button"
      onClick={(event) => void onCopy(event)}
      title={`${label}：${id}（点击复制）`}
      aria-label={`复制${label} ${shortId(id, length)}`}
      className={cn(
        'inline-flex max-w-full items-center gap-1 rounded font-mono text-ink-subtle transition-colors duration-150 hover:text-ink',
        className,
      )}
    >
      <span className="truncate">{shortId(id, length)}</span>
      {copied ? (
        <Check className="size-3 shrink-0 text-ok" aria-hidden="true" />
      ) : (
        <Copy className="size-3 shrink-0 opacity-60" aria-hidden="true" />
      )}
    </button>
  )
}
