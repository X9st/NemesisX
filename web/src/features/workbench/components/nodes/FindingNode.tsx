import { Bug } from 'lucide-react'

import { NodeShell, type WorkbenchNodeProps } from '@/features/workbench/components/nodes/NodeShell'
import { severityLabel } from '@/lib/findingStatus'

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
        <p className="mt-1 text-[12px] text-danger">严重级别：{severityLabel(data.severity ?? '')}</p>
      ) : null}
    </NodeShell>
  )
}
