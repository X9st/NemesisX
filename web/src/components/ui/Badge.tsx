import type { ReactNode } from 'react'

import { cn } from '@/components/ui/cn'

export type Tone = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger' | 'info'

const TONES: Record<Tone, string> = {
  neutral: 'border-line bg-panel-raised text-ink-muted',
  accent: 'border-accent/40 bg-accent-soft text-accent',
  ok: 'border-ok/30 bg-ok/10 text-ok',
  warn: 'border-warn/30 bg-warn/10 text-warn',
  danger: 'border-danger/30 bg-danger/10 text-danger',
  info: 'border-line-strong bg-panel text-ink',
}

interface BadgeProps {
  tone?: Tone
  children: ReactNode
  className?: string
  mono?: boolean
  title?: string
}

export function Badge({ tone = 'neutral', children, className, mono = false, title }: BadgeProps) {
  return (
    <span
      title={title}
      className={cn(
        'inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[13px] leading-none whitespace-nowrap',
        mono && 'font-mono',
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  )
}
