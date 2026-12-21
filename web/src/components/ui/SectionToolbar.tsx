import type { ReactNode } from 'react'

interface SectionToolbarProps {
  title: string
  description?: string
  action?: ReactNode
}

/** Consistent section header with a concise subtitle and right-aligned action. */
export function SectionToolbar({ title, description, action }: SectionToolbarProps) {
  void description
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <h3 className="text-[13px] font-semibold tracking-tight text-slate-900">{title}</h3>
      </div>
      {action ? <div className="flex shrink-0 items-center gap-2">{action}</div> : null}
    </div>
  )
}
