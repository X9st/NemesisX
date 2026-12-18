import { BrainCircuit } from 'lucide-react'

import { NodeShell, type WorkbenchNodeProps } from '@/features/workbench/components/nodes/NodeShell'

export function PlanNode({ data, selected, showHandles }: WorkbenchNodeProps) {
  return (
    <NodeShell
      data={data}
      selected={selected}
      showHandles={showHandles}
      icon={<BrainCircuit className="size-3" aria-hidden="true" />}
      iconClass="bg-accent-soft text-accent"
    />
  )
}
