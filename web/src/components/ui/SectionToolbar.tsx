import type { ReactNode } from 'react'

interface SectionToolbarProps {
  title: string
  description?: string
  action?: ReactNode
}

/** Consistent section header with a concise subtitle and right-aligned action. */
export function SectionToolbar({ title, description, action }: SectionToolbarProps) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        {description ? (
          <p className="mt-0.5 max-w-3xl text-xs leading-relaxed text-ink-muted">{description}</p>
        ) : null}
      </div>
      {action ? <div className="flex shrink-0 items-center gap-2">{action}</div> : null}
    </div>
  )
}
