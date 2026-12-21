import { GitBranch } from 'lucide-react'

import { NodeShell, type WorkbenchNodeProps } from '@/features/workbench/components/nodes/NodeShell'

export function BranchNode({ data, selected, showHandles }: WorkbenchNodeProps) {
  return (
    <NodeShell
      data={data}
      selected={selected}
      showHandles={showHandles}
      icon={<GitBranch className="size-3" aria-hidden="true" />}
      iconClass="bg-accent-soft text-accent"
    />
  )
}
