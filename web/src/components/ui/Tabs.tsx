import type { ReactNode } from 'react'

import { cn } from '@/components/ui/cn'

export interface TabItem {
  id: string
  label: string
  icon?: ReactNode
  count?: number
}

interface TabsProps {
  tabs: readonly TabItem[]
  active: string
  onChange: (id: string) => void
  className?: string
  size?: 'sm' | 'md'
}

export function Tabs({ tabs, active, onChange, className, size = 'sm' }: TabsProps) {
  return (
    <div
      role="tablist"
      className={cn(
        'inline-flex flex-wrap items-center gap-0.5 rounded-lg bg-slate-200/60 p-0.5',
        className,
      )}
    >
      {tabs.map((tab) => {
        const selected = tab.id === active
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={selected}
            onClick={() => onChange(tab.id)}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md px-3 font-medium transition-colors duration-150',
              size === 'sm' ? 'h-8 text-[13px]' : 'h-8 text-[13px]',
              selected
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900',
            )}
          >
            {tab.icon}
            {tab.label}
            {typeof tab.count === 'number' ? (
              <span className="rounded bg-slate-100 px-1.5 text-[12px] text-slate-600 tabular-nums">
                {tab.count}
              </span>
            ) : null}
          </button>
        )
      })}
    </div>
  )
}
