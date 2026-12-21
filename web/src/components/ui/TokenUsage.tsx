import { cn } from '@/components/ui/cn'
import { tokenUsageParts } from '@/lib/format'

interface TokenUsageProps {
  usage: Record<string, unknown> | null | undefined
  className?: string
  title?: string
}

/**
 * Three-part token breakdown (`入 · 缓 · 出`): labels/separators in slate-500,
 * numbers in slate-900 medium, single line with tabular figures.
 */
export function TokenUsage({ usage, className, title }: TokenUsageProps) {
  const parts = tokenUsageParts(usage)
  const label = `入 ${parts.input} · 缓 ${parts.cached} · 出 ${parts.output}`
  return (
    <span
      className={cn('inline whitespace-nowrap tabular-nums', className)}
      title={title ?? `Token 用量：${label}`}
      aria-label={label}
    >
      <span className="text-slate-500">入</span>{' '}
      <span className="font-medium text-slate-900">{parts.input}</span>
      <span className="text-slate-500"> · </span>
      <span className="text-slate-500">缓</span>{' '}
      <span className="font-medium text-slate-900">{parts.cached}</span>
      <span className="text-slate-500"> · </span>
      <span className="text-slate-500">出</span>{' '}
      <span className="font-medium text-slate-900">{parts.output}</span>
    </span>
  )
}
