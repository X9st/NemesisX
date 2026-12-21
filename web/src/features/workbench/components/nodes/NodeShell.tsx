import type { ReactNode } from 'react'
import { Handle, Position } from '@xyflow/react'

import { cn } from '@/components/ui/cn'
import type { GraphNodeData, NodeTone } from '@/features/workbench/graph/buildGraph'

const TONE_BORDER: Record<NodeTone, string> = {
  neutral: 'border-line-strong',
  accent: 'border-accent/50',
  ok: 'border-ok/50',
  warn: 'border-warn/50',
  danger: 'border-danger/50',
}

const HANDLE_STYLE = {
  width: 8,
  height: 8,
  border: 'none',
  background: 'var(--line-strong)',
}

export interface WorkbenchNodeProps {
  data: GraphNodeData
  selected?: boolean
  showHandles?: boolean
}

interface NodeShellProps extends WorkbenchNodeProps {
  icon: ReactNode
  iconClass: string
  children?: ReactNode
}

export function NodeShell({
  data,
  selected = false,
  showHandles = true,
  icon,
  iconClass,
  children,
}: NodeShellProps) {
  return (
    <div
      data-role={data.role}
      data-node-kind={data.kind}
      className={cn(
        'w-56 rounded-lg border bg-panel px-3 py-2 text-left shadow-sm transition-colors duration-150',
        selected ? 'border-accent ring-1 ring-accent/40' : TONE_BORDER[data.tone],
      )}
    >
      {showHandles ? (
        <>
          <Handle type="target" position={Position.Left} style={HANDLE_STYLE} />
          <Handle type="source" position={Position.Right} style={HANDLE_STYLE} />
        </>
      ) : null}
      <div className="flex items-center gap-1.5">
        <span
          className={cn('flex size-5 shrink-0 items-center justify-center rounded', iconClass)}
        >
          {icon}
        </span>
        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink">
          {data.label}
        </span>
        {data.badge ? (
          <span className="shrink-0 rounded bg-panel-raised px-1 py-0.5 font-mono text-[12px] leading-none text-ink-muted">
            {data.badge}
          </span>
        ) : null}
      </div>
      {children}
      {data.subtitle ? (
        <p className="mt-1 truncate font-mono text-[12px] leading-relaxed text-ink-subtle">
          {data.subtitle}
        </p>
      ) : null}
    </div>
  )
}
