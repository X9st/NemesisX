import { Layers } from 'lucide-react'

import { NodeShell, type WorkbenchNodeProps } from '@/features/workbench/components/nodes/NodeShell'

export function ToolGroupNode({ data, selected, showHandles }: WorkbenchNodeProps) {
  const expanded = data.expanded === true
  const groupId = data.groupId ?? data.checkpointId
  return (
    <NodeShell
      data={data}
      selected={selected}
      showHandles={showHandles}
      icon={<Layers className="size-3" aria-hidden="true" />}
      iconClass={
        data.role === 'verifier' ? 'bg-warn/10 text-warn' : 'bg-ok/10 text-ok'
      }
    >
      <div className="mt-1.5 flex items-center justify-between gap-2">
        <span className="min-w-0 truncate text-[11px] text-ink-subtle">
          {expanded
            ? `已展开 ${data.groupCount ?? 0} 个连续工具调用`
            : `已折叠 ${data.groupCount ?? 0} 个连续工具调用`}
        </span>
        <button
          type="button"
          aria-label={expanded ? '收起工具调用组' : '展开工具调用组'}
          onClick={(event) => {
            event.stopPropagation()
            data.onToggleGroup?.(groupId)
          }}
          className="shrink-0 rounded px-1 py-0.5 text-[11px] font-medium text-accent transition-colors duration-150 hover:bg-accent-soft"
        >
          {expanded ? '收起' : '展开'}
        </button>
      </div>
    </NodeShell>
  )
}
