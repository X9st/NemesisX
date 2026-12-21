import {
  CircleAlert,
  Clock3,
  Layers3,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
  type LucideIcon,
} from 'lucide-react'

import { cn } from '@/components/ui/cn'
import type { FindingStatKind, FindingStats } from '@/features/findings/findingsCenterUtils'

interface StatCardConfig {
  key: FindingStatKind
  label: string
  icon: LucideIcon
  iconClass: string
}

const CARDS: readonly StatCardConfig[] = [
  { key: 'total', label: '发现总数', icon: Layers3, iconClass: 'text-slate-500' },
  { key: 'pending', label: '待处理', icon: Clock3, iconClass: 'text-amber-500' },
  { key: 'critical', label: '严重', icon: ShieldAlert, iconClass: 'text-red-600' },
  { key: 'high', label: '高危', icon: TriangleAlert, iconClass: 'text-orange-500' },
  { key: 'medium', label: '中危', icon: CircleAlert, iconClass: 'text-amber-500' },
  { key: 'low', label: '低危', icon: ShieldCheck, iconClass: 'text-sky-600' },
]

interface FindingStatsCardsProps {
  stats: FindingStats
  active: FindingStatKind | null
  onSelect: (kind: FindingStatKind) => void
}

export function FindingStatsCards({ stats, active, onSelect }: FindingStatsCardsProps) {
  return (
    <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 xl:grid-cols-6">
      {CARDS.map((card) => {
        const Icon = card.icon
        const selected = active === card.key
        return (
          <button
            key={card.key}
            type="button"
            aria-label={`${card.label} ${stats[card.key]}`}
            aria-pressed={selected}
            onClick={() => onSelect(card.key)}
            className={cn(
              'flex flex-col gap-3 rounded-xl border bg-white p-5 text-left transition-colors duration-150',
              selected
                ? 'border-slate-900 ring-1 ring-slate-900/10'
                : 'border-slate-200/80 hover:border-slate-300',
            )}
          >
            <span className="text-[12px] font-normal text-slate-500">{card.label}</span>
            <span className="flex items-center gap-2">
              <Icon className={cn('size-4', card.iconClass)} aria-hidden="true" />
              <span className="text-[20px] leading-none font-semibold text-slate-900 tabular-nums">
                {stats[card.key]}
              </span>
            </span>
          </button>
        )
      })}
    </div>
  )
}
