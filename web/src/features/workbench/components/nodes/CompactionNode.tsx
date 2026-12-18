import { Layers } from 'lucide-react'

import { NodeShell, type WorkbenchNodeProps } from '@/features/workbench/components/nodes/NodeShell'

export function CompactionNode({ data, selected, showHandles }: WorkbenchNodeProps) {
  return (
    <NodeShell
      data={data}
      selected={selected}
      showHandles={showHandles}
      icon={<Layers className="size-3" aria-hidden="true" />}
      iconClass="bg-panel-raised text-ink-subtle"
    />
  )
}
