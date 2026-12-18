import type { ReactNode } from 'react'
import { CircleCheck, CircleExclamationPoint, Info, OctagonX } from 'lucide-react'

import { cn } from '@/components/ui/cn'

export type NoticeTone = 'info' | 'warn' | 'danger' | 'ok'

const TONES: Record<NoticeTone, string> = {
  info: 'border-line bg-panel-raised text-ink-muted',
  warn: 'border-warn/30 bg-warn/10 text-warn',
  danger: 'border-danger/30 bg-danger/10 text-danger',
  ok: 'border-ok/30 bg-ok/10 text-ok',
}

const ICONS: Record<NoticeTone, typeof Info> = {
  info: Info,
  warn: CircleExclamationPoint,
  danger: OctagonX,
  ok: CircleCheck,
}

interface NoticeProps {
  tone?: NoticeTone
  children: ReactNode
  className?: string
  actions?: ReactNode
}

export function Notice({ tone = 'info', children, className, actions }: NoticeProps) {
  const Icon = ICONS[tone]
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn(
        'flex items-start gap-2 rounded-md border px-3 py-2 text-xs leading-relaxed',
        TONES[tone],
        className,
      )}
    >
      <Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      <div className="min-w-0 flex-1 break-words">{children}</div>
      {actions ? <div className="flex shrink-0 items-center gap-1.5">{actions}</div> : null}
    </div>
  )
}
