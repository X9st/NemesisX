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
      className={cn('flex items-center gap-1 border-b border-line px-1', className)}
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
              'inline-flex items-center gap-1.5 border-b-2 px-2.5 transition-colors duration-150',
              size === 'sm' ? 'h-8 text-[11px]' : 'h-9 text-xs',
              selected
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink',
            )}
          >
            {tab.icon}
            {tab.label}
            {typeof tab.count === 'number' ? (
              <span className="rounded bg-panel-raised px-1 font-mono text-[10px] text-ink-subtle">
                {tab.count}
              </span>
            ) : null}
          </button>
        )
      })}
    </div>
  )
}
