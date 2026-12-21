import { cn } from '@/components/ui/cn'
import {
  ASSET_DIMENSION_META,
  type AssetDimensionMeta,
} from '@/features/assets/assetDimensions'
import type { AssetDimension } from '@/api/types'

interface AssetDimensionTabsProps {
  active: AssetDimension
  counts: Record<string, number>
  onChange: (dimension: AssetDimension) => void
}

function TabButton({
  meta,
  active,
  count,
  onSelect,
}: {
  meta: AssetDimensionMeta
  active: boolean
  count: number
  onSelect: () => void
}) {
  const Icon = meta.icon
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      title={meta.description}
      onClick={onSelect}
      className={cn(
        'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg px-3.5 text-[13px] font-medium transition-colors duration-150',
        active
          ? 'bg-white text-slate-900 shadow-sm'
          : 'text-slate-600 hover:bg-white/60 hover:text-slate-900',
      )}
    >
      <Icon className="size-3.5" aria-hidden="true" />
      {meta.label}
      <span
        className={cn(
          'ml-0.5 font-mono text-[12px] font-normal tabular-nums',
          active ? 'text-slate-600' : 'text-slate-500',
        )}
      >
        {count}
      </span>
    </button>
  )
}

export function AssetDimensionTabs({
  active,
  counts,
  onChange,
}: AssetDimensionTabsProps) {
  return (
    <div className="overflow-x-auto">
      <div
        role="tablist"
        aria-label="资产维度"
        className="inline-flex min-w-full items-center gap-1 rounded-xl bg-slate-100 p-1"
      >
        {ASSET_DIMENSION_META.map((meta) => (
          <TabButton
            key={meta.id}
            meta={meta}
            active={active === meta.id}
            count={counts[meta.id] ?? 0}
            onSelect={() => onChange(meta.id)}
          />
        ))}
      </div>
    </div>
  )
}
