import type { LucideIcon } from 'lucide-react'
import { LoaderCircle } from 'lucide-react'

import { cn } from '@/components/ui/cn'

export type IconButtonTone = 'neutral' | 'danger'

const BASE =
  'inline-flex size-8 shrink-0 items-center justify-center rounded-md border transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45'

const TONES: Record<IconButtonTone, string> = {
  neutral:
    'border-line bg-panel text-ink-muted hover:border-line-strong hover:bg-panel-raised hover:text-ink',
  danger: 'border-danger/40 bg-danger/10 text-danger hover:border-danger/60 hover:bg-danger/20',
}

/** Shared square icon-only action button recipe for table operation columns. */
export function iconActionClass(tone: IconButtonTone = 'neutral'): string {
  return cn(BASE, TONES[tone])
}

interface IconButtonProps {
  icon: LucideIcon
  label: string
  title?: string
  tone?: IconButtonTone
  loading?: boolean
  disabled?: boolean
  type?: 'button' | 'submit'
  className?: string
  onClick?: () => void
}

/** Compact 32px icon action with accessible label and hover tooltip. */
export function IconButton({
  icon: Icon,
  label,
  title,
  tone = 'neutral',
  loading = false,
  disabled = false,
  type = 'button',
  className,
  onClick,
}: IconButtonProps) {
  return (
    <button
      type={type}
      aria-label={label}
      title={title ?? label}
      disabled={disabled || loading}
      onClick={onClick}
      className={cn(iconActionClass(tone), className)}
    >
      {loading ? (
        <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
      ) : (
        <Icon className="size-4" aria-hidden="true" />
      )}
    </button>
  )
}
