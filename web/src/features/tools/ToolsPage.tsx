import { useState } from 'react'
import { Plug, Terminal, Wrench } from 'lucide-react'

import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { Tabs, type TabItem } from '@/components/ui/Tabs'
import { BuiltinToolsTab } from '@/features/tools/BuiltinToolsTab'
import { CustomToolsTab } from '@/features/tools/CustomToolsTab'
import { McpServersTab } from '@/features/tools/McpServersTab'
import { useWorkspaceId } from '@/hooks/useWorkspace'

type ToolsTab = 'builtin' | 'mcp' | 'custom'

const TABS: TabItem[] = [
  {
    id: 'builtin',
    label: '系统内置工具',
    icon: <Wrench className="size-4" aria-hidden="true" />,
  },
  {
    id: 'mcp',
    label: 'MCP 服务',
    icon: <Plug className="size-4" aria-hidden="true" />,
  },
  {
    id: 'custom',
    label: '自定义工具',
    icon: <Terminal className="size-4" aria-hidden="true" />,
  },
]

export function ToolsPage() {
  const workspaceId = useWorkspaceId()
  const [active, setActive] = useState<ToolsTab>('builtin')

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-6 px-6 py-8 lg:px-10">
        <PageHeader
          title="工具与 MCP"
          description="查看平台开箱即用的系统内置工具，并统一管理外部 MCP 工具服务与自定义沙箱工具。"
        />

        {!workspaceId ? (
          <Notice tone="warn">尚未选择工作空间，请先在系统设置中创建或选择工作空间。</Notice>
        ) : (
          <>
            <Tabs
              tabs={TABS}
              active={active}
              onChange={(id) => setActive(id as ToolsTab)}
              size="md"
            />
            {active === 'builtin' ? <BuiltinToolsTab workspaceId={workspaceId} /> : null}
            {active === 'mcp' ? <McpServersTab workspaceId={workspaceId} /> : null}
            {active === 'custom' ? <CustomToolsTab workspaceId={workspaceId} /> : null}
          </>
        )}
      </div>
    </div>
  )
}
