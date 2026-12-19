import { useState } from 'react'
import { Bell, Cpu, KeyRound, ScrollText, Settings2, Users } from 'lucide-react'

import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { Tabs, type TabItem } from '@/components/ui/Tabs'
import { AuditLogsSection } from '@/features/settings/AuditLogsSection'
import { ChannelsSection } from '@/features/settings/ChannelsSection'
import { LlmEndpointsSection } from '@/features/settings/LlmEndpointsSection'
import { MembersSection } from '@/features/settings/MembersSection'
import { SecretsSection } from '@/features/settings/SecretsSection'
import { WorkspaceSection } from '@/features/settings/WorkspaceSection'
import { useWorkspaceId } from '@/hooks/useWorkspace'

type SettingsTab = 'workspace' | 'members' | 'secrets' | 'llm' | 'channels' | 'audit'

const TABS: TabItem[] = [
  { id: 'workspace', label: '工作区', icon: <Settings2 className="size-4" aria-hidden="true" /> },
  { id: 'members', label: '成员', icon: <Users className="size-4" aria-hidden="true" /> },
  { id: 'secrets', label: '凭证管理', icon: <KeyRound className="size-4" aria-hidden="true" /> },
  { id: 'llm', label: '模型路由', icon: <Cpu className="size-4" aria-hidden="true" /> },
  { id: 'channels', label: '通知渠道', icon: <Bell className="size-4" aria-hidden="true" /> },
  { id: 'audit', label: '审计日志', icon: <ScrollText className="size-4" aria-hidden="true" /> },
]

export function SettingsPage() {
  const workspaceId = useWorkspaceId()
  const [active, setActive] = useState<SettingsTab>('workspace')

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-6 px-6 py-8 lg:px-10">
        <PageHeader
          title="系统与工作空间设置"
          description="管理工作空间与成员权限、凭证、模型路由、通知渠道，并查看不可篡改的审计日志。"
        />

        <Tabs
          tabs={TABS}
          active={active}
          onChange={(id) => setActive(id as SettingsTab)}
          size="md"
        />

        {!workspaceId && active !== 'workspace' ? (
          <Notice tone="warn">
            尚未选择工作空间。请先在「工作区」标签页创建或选择一个工作空间。
          </Notice>
        ) : null}

        {active === 'workspace' ? <WorkspaceSection /> : null}
        {active === 'members' && workspaceId ? <MembersSection /> : null}
        {active === 'secrets' && workspaceId ? <SecretsSection /> : null}
        {active === 'llm' && workspaceId ? <LlmEndpointsSection /> : null}
        {active === 'channels' && workspaceId ? <ChannelsSection /> : null}
        {active === 'audit' && workspaceId ? <AuditLogsSection /> : null}
      </div>
    </div>
  )
}
