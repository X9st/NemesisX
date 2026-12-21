import type { ReactNode } from 'react'

import { cn } from '@/components/ui/cn'

export type Tone = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger' | 'info'

const TONES: Record<Tone, string> = {
  neutral: 'border-slate-200/80 bg-slate-100 text-slate-700',
  accent: 'border-slate-200/80 bg-slate-100 text-slate-700',
  ok: 'border-emerald-200/80 bg-emerald-50 text-emerald-700',
  warn: 'border-amber-200/80 bg-amber-50 text-amber-700',
  danger: 'border-red-200/80 bg-red-50 text-red-600',
  info: 'border-slate-200/80 bg-slate-100 text-slate-700',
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
        'inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[12px] leading-none font-medium whitespace-nowrap',
        mono && 'font-mono',
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  )
}
