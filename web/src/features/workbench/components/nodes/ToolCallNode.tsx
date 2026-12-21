import { Terminal } from 'lucide-react'

import { NodeShell, type WorkbenchNodeProps } from '@/features/workbench/components/nodes/NodeShell'

export function ToolCallNode({ data, selected, showHandles }: WorkbenchNodeProps) {
  return (
    <NodeShell
      data={data}
      selected={selected}
      showHandles={showHandles}
      icon={<Terminal className="size-3" aria-hidden="true" />}
      iconClass={
        data.blocked
          ? 'bg-danger/10 text-danger'
          : data.role === 'verifier'
            ? 'bg-warn/10 text-warn'
            : 'bg-ok/10 text-ok'
      }
    >
      {data.blocked ? (
        <p className="mt-1 rounded bg-danger/10 px-1.5 py-0.5 text-[12px] text-danger">
          安全护栏已拦截该请求
        </p>
      ) : null}
    </NodeShell>
  )
}
