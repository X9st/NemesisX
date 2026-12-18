import { Link } from '@tanstack/react-router'

import { CompassIcon } from '@/components/icons'

interface PlaceholderPageProps {
  title: string
  milestone: string
  description: string
}

export function PlaceholderPage({ title, milestone, description }: PlaceholderPageProps) {
  return (
    <div className="mx-auto w-full max-w-5xl px-6 py-8 md:px-10 md:py-10">
      <header>
        <p className="font-mono text-xs text-ink-subtle">{milestone}</p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink">{title}</h1>
        <p className="mt-2 max-w-xl text-sm text-ink-muted">{description}</p>
      </header>

      <div className="mt-8 flex max-w-xl items-start gap-4 rounded-xl border border-dashed border-line-strong bg-panel px-5 py-5">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-panel-raised text-ink-muted">
          <CompassIcon className="size-5" />
        </span>
        <div>
          <p className="text-sm font-medium text-ink">该模块将在 {milestone} 交付</p>
          <p className="mt-1 text-xs leading-relaxed text-ink-muted">
            Milestone 0 仅提供全局工作台外壳与导航占位，业务数据、权限与交互将在对应里程碑接入。
          </p>
          <Link
            to="/"
            className="mt-3 inline-flex items-center gap-1.5 text-xs font-medium text-accent hover:underline"
          >
            返回总览
          </Link>
        </div>
      </div>
    </div>
  )
}
