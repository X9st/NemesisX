import { LoaderCircle } from 'lucide-react'

import { cn } from '@/components/ui/cn'

export function Spinner({ className, label }: { className?: string; label?: string }) {
  return (
    <span
      role="status"
      aria-label={label ?? '加载中'}
      className={cn('inline-flex items-center gap-2 text-xs text-ink-muted', className)}
    >
      <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
      {label ? <span>{label}</span> : null}
    </span>
  )
}

export function CenteredSpinner({ label = '加载中…' }: { label?: string }) {
  return (
    <div className="flex h-full min-h-32 w-full items-center justify-center">
      <Spinner label={label} />
    </div>
  )
}
