import { ChevronDown, ChevronUp, MessageSquare, Network, Terminal } from 'lucide-react'

import { Tabs, type TabItem } from '@/components/ui/Tabs'
import { cn } from '@/components/ui/cn'
import { SandboxTerminal } from '@/features/workbench/components/SandboxTerminal'
import { SideQuestionsPanel } from '@/features/workbench/components/SideQuestionsPanel'
import { TrafficTable } from '@/features/workbench/components/TrafficTable'
import type { TerminalEntry, TrafficEntry } from '@/stores/eventStore'

export type DrawerTab = 'traffic' | 'terminal' | 'questions'

interface BottomDrawerProps {
  engagementId: string
  checkpointId: string | null
  traffic: readonly TrafficEntry[]
  terminal: readonly TerminalEntry[]
  activeTab: DrawerTab
  collapsed: boolean
  onTabChange: (tab: DrawerTab) => void
  onCollapsedChange: (collapsed: boolean) => void
  onClearTerminal: () => void
}

export function BottomDrawer({
  engagementId,
  checkpointId,
  traffic,
  terminal,
  activeTab,
  collapsed,
  onTabChange,
  onCollapsedChange,
  onClearTerminal,
}: BottomDrawerProps) {
  const tabs: TabItem[] = [
    {
      id: 'traffic',
      label: '实时流量',
      icon: <Network className="size-3" aria-hidden="true" />,
      count: traffic.length,
    },
    {
      id: 'terminal',
      label: '沙箱终端',
      icon: <Terminal className="size-3" aria-hidden="true" />,
      count: terminal.length,
    },
    {
      id: 'questions',
      label: 'AI 助手',
      icon: <MessageSquare className="size-3" aria-hidden="true" />,
    },
  ]

  return (
    <section
      aria-label="底部抽屉"
      className={cn(
        'flex shrink-0 flex-col border-t border-line bg-panel',
        collapsed ? 'h-9' : 'h-64',
      )}
    >
      <div className="flex shrink-0 items-center gap-1 pr-2">
        <Tabs
          tabs={tabs}
          active={activeTab}
          onChange={(id) => {
            onTabChange(id as DrawerTab)
            onCollapsedChange(false)
          }}
          className="min-w-0 flex-1 border-b-0"
        />
        <button
          type="button"
          onClick={() => onCollapsedChange(!collapsed)}
          aria-label={collapsed ? '展开底部抽屉' : '收起底部抽屉'}
          aria-expanded={!collapsed}
          className="flex size-7 shrink-0 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
        >
          {collapsed ? (
            <ChevronUp className="size-4" aria-hidden="true" />
          ) : (
            <ChevronDown className="size-4" aria-hidden="true" />
          )}
        </button>
      </div>

      {!collapsed ? (
        <div className="min-h-0 flex-1">
          {activeTab === 'traffic' ? <TrafficTable rows={traffic} /> : null}
          {activeTab === 'terminal' ? (
            <SandboxTerminal chunks={terminal} onClear={onClearTerminal} />
          ) : null}
          {activeTab === 'questions' ? (
            <SideQuestionsPanel engagementId={engagementId} checkpointId={checkpointId} />
          ) : null}
        </div>
      ) : null}
    </section>
  )
}
