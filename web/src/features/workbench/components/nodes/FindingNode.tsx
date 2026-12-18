import { Bug } from 'lucide-react'

import { NodeShell, type WorkbenchNodeProps } from '@/features/workbench/components/nodes/NodeShell'

export function FindingNode({ data, selected, showHandles }: WorkbenchNodeProps) {
  return (
    <NodeShell
      data={data}
      selected={selected}
      showHandles={showHandles}
      icon={<Bug className="size-3" aria-hidden="true" />}
      iconClass="bg-danger/10 text-danger"
    >
      {data.severity ? (
        <p className="mt-1 font-mono text-[10px] text-danger">严重级别：{data.severity}</p>
      ) : null}
    </NodeShell>
  )
}
