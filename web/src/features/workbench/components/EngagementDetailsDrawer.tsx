import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { PenLine } from 'lucide-react'

import { listCustomTools, listMcpServers, listSkills } from '@/api/extensions'
import type { EngagementOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { SlideDrawer } from '@/components/ui/SlideDrawer'
import { Tabs } from '@/components/ui/Tabs'
import { EngagementPlanningPanel } from '@/features/workbench/components/EngagementPlanningPanel'
import { operationModeLabel } from '@/lib/labels'

interface EngagementDetailsDrawerProps {
  open: boolean
  engagement: EngagementOut | null
  onClose: () => void
  onEdit?: () => void
}

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

function numberOrZero(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function limitLabel(value: unknown): string {
  const parsed = numberOrZero(value)
  return parsed > 0 ? String(parsed) : '不限制'
}

function extractScopePatterns(description: string, note: string): string[] {
  const text = `${description}\n${note}`
  const found = new Set<string>()
  const urlMatches = text.match(/https?:\/\/[^\s，。；;、,)"'<>]+/g) ?? []
  for (const raw of urlMatches) {
    try {
      const parsed = new URL(raw)
      if (parsed.hostname) {
        found.add(parsed.hostname)
      }
    } catch {
      // Ignore malformed URL fragments in free-form notes.
    }
  }
  const hostMatches = text.match(
    /\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?\b|\b(?:\d{1,3}\.){3}\d{1,3}\b/gi,
  )
  for (const raw of hostMatches ?? []) {
    found.add(raw.toLowerCase())
  }
  return Array.from(found).slice(0, 12)
}

function DetailSection({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="flex flex-col gap-2 border-b border-line pb-4 last:border-b-0 last:pb-0">
      <h3 className="text-[13px] font-semibold tracking-wide text-ink">{title}</h3>
      {children}
    </section>
  )
}

function ConfigRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3 text-[13px]">
      <dt className="w-24 shrink-0 text-ink-subtle">{label}</dt>
      <dd className="min-w-0 flex-1 break-words text-ink">{children}</dd>
    </div>
  )
}

export function EngagementDetailsDrawer({
  open,
  engagement,
  onClose,
  onEdit,
}: EngagementDetailsDrawerProps) {
  const [tab, setTab] = useState<'details' | 'planning'>('details')
  useEffect(() => {
    if (!open) {
      setTab('details')
    }
  }, [open])
  const workspaceId = engagement?.workspace_id ?? ''
  const enabled = open && Boolean(workspaceId)
  const skillsQuery = useQuery({
    queryKey: ['skills', workspaceId],
    queryFn: () => listSkills(workspaceId),
    enabled,
    staleTime: 30_000,
  })
  const mcpQuery = useQuery({
    queryKey: ['mcp-servers', workspaceId],
    queryFn: () => listMcpServers(workspaceId),
    enabled,
    staleTime: 30_000,
  })
  const toolsQuery = useQuery({
    queryKey: ['custom-tools', workspaceId],
    queryFn: () => listCustomTools(workspaceId),
    enabled,
  })

  const safety = useMemo(
    () => asRecord(engagement?.safety_policy),
    [engagement?.safety_policy],
  )
  const note = typeof safety.note === 'string' ? safety.note.trim() : ''
  const description = (engagement?.description ?? '').trim()
  const scopePatterns = useMemo(
    () => extractScopePatterns(description, note),
    [description, note],
  )

  const skillIds = useMemo(
    () => new Set((engagement?.skill_ids ?? []).map(String)),
    [engagement?.skill_ids],
  )
  const mcpIds = useMemo(
    () => new Set((engagement?.mcp_server_ids ?? []).map(String)),
    [engagement?.mcp_server_ids],
  )
  const toolIds = useMemo(
    () => new Set((engagement?.custom_tool_ids ?? []).map(String)),
    [engagement?.custom_tool_ids],
  )
  const mountedSkills = (skillsQuery.data ?? []).filter((item) => skillIds.has(item.id))
  const mountedMcp = (mcpQuery.data ?? []).filter((item) => mcpIds.has(item.id))
  const mountedTools = (toolsQuery.data ?? []).filter((item) => toolIds.has(item.id))
  const runnerEntries = Object.entries(engagement?.runner_selector ?? {})
  const concurrency = numberOrZero(safety.max_concurrency) > 0
    ? numberOrZero(safety.max_concurrency)
    : 3

  return (
    <SlideDrawer
      open={open}
      title="任务详情与配置"
      description={engagement ? engagement.name : undefined}
      surfaceClassName="workbench-light"
      onClose={onClose}
      headerActions={
        onEdit ? (
          <Button
            variant="secondary"
            size="sm"
            icon={<PenLine className="size-3.5" aria-hidden="true" />}
            onClick={onEdit}
          >
            编辑配置
          </Button>
        ) : undefined
      }
    >
      {!engagement ? null : (
        <div className="flex flex-col gap-4">
          <Tabs
            tabs={[
              { id: 'details', label: '任务详情' },
              { id: 'planning', label: '目标与约束' },
            ]}
            active={tab}
            onChange={(id) => setTab(id === 'planning' ? 'planning' : 'details')}
          />
          {tab === 'planning' ? (
            <EngagementPlanningPanel engagementId={engagement.id} engagement={engagement} />
          ) : (
          <div className="flex flex-col gap-4">
          <DetailSection title="任务描述与指令备注">
            <div className="flex flex-col gap-1">
              <span className="text-[12px] font-medium text-ink-subtle">任务描述</span>
              <p className="text-[13px] leading-relaxed whitespace-pre-wrap break-words text-ink">
                {description || '未填写任务描述'}
              </p>
            </div>
            <div className="flex flex-col gap-1">
              <span className="text-[12px] font-medium text-ink-subtle">指令备注</span>
              {note ? (
                <p
                  data-testid="engagement-details-note"
                  className="rounded-md border border-line bg-canvas px-3 py-2 text-[13px] leading-relaxed whitespace-pre-wrap break-words text-ink"
                >
                  {note}
                </p>
              ) : (
                <p className="text-[13px] text-ink-subtle">未填写指令备注</p>
              )}
            </div>
          </DetailSection>

          <DetailSection title="测试目标与授权范围规则">
            {description ? (
              <p className="text-[13px] leading-relaxed whitespace-pre-wrap break-words text-ink-muted">
                {description}
              </p>
            ) : null}
            {scopePatterns.length > 0 ? (
              <div className="flex flex-col gap-1.5">
                <span className="text-[12px] text-ink-subtle">
                  以下授权范围由任务描述与指令备注自动推导：
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {scopePatterns.map((pattern) => (
                    <span
                      key={pattern}
                      className="rounded bg-panel-raised px-1.5 py-0.5 font-mono text-[12px] text-ink-muted"
                    >
                      {pattern}
                    </span>
                  ))}
                </div>
              </div>
            ) : (
              <p className="text-[13px] text-ink-subtle">
                尚未在描述或备注中识别到明确目标范围，请通过「编辑配置」补充测试目标与授权范围。
              </p>
            )}
          </DetailSection>

          <DetailSection title="运行配置">
            <dl className="flex flex-col gap-2">
              <ConfigRow label="安全模式">
                <Badge tone={engagement.operation_mode === 'ACTIVE_VERIFY' ? 'warn' : 'info'}>
                  {operationModeLabel(engagement.operation_mode)}
                </Badge>
              </ConfigRow>
              <ConfigRow label="并发数">{concurrency}</ConfigRow>
              <ConfigRow label="最大步数">{limitLabel(safety.max_steps)}</ConfigRow>
              <ConfigRow label="Token 预算">
                {limitLabel(safety.token_budget ?? safety.max_tokens)}
              </ConfigRow>
              <ConfigRow label="扫描节点条件">
                {runnerEntries.length === 0 ? (
                  '任意在线节点'
                ) : (
                  <span className="flex flex-wrap gap-1.5">
                    {runnerEntries.map(([key, value]) => (
                      <span
                        key={key}
                        className="rounded bg-panel-raised px-1.5 py-0.5 font-mono text-[12px] text-ink-muted"
                      >
                        {key}={String(value)}
                      </span>
                    ))}
                  </span>
                )}
              </ConfigRow>
            </dl>
          </DetailSection>

          <DetailSection title="已挂载 Skill 技能与 MCP / 自定义工具">
            <div className="flex flex-col gap-3">
              <div className="flex flex-col gap-1">
                <span className="text-[12px] font-medium text-ink-subtle">
                  Skill 技能（{skillIds.size}）
                </span>
                {skillsQuery.isPending && skillIds.size > 0 ? (
                  <span className="text-[13px] text-ink-subtle">正在加载…</span>
                ) : mountedSkills.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {mountedSkills.map((skill) => (
                      <Badge key={skill.id} tone="accent">
                        {skill.name}
                      </Badge>
                    ))}
                  </div>
                ) : (
                  <span className="text-[13px] text-ink-subtle">未挂载技能</span>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <span className="text-[12px] font-medium text-ink-subtle">
                  MCP 服务（{mcpIds.size}）
                </span>
                {mcpQuery.isPending && mcpIds.size > 0 ? (
                  <span className="text-[13px] text-ink-subtle">正在加载…</span>
                ) : mountedMcp.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {mountedMcp.map((server) => (
                      <Badge key={server.id} tone="info">
                        {server.name}
                      </Badge>
                    ))}
                  </div>
                ) : (
                  <span className="text-[13px] text-ink-subtle">未挂载 MCP 服务</span>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <span className="text-[12px] font-medium text-ink-subtle">
                  自定义工具（{toolIds.size}）
                </span>
                {toolsQuery.isPending && toolIds.size > 0 ? (
                  <span className="text-[13px] text-ink-subtle">正在加载…</span>
                ) : mountedTools.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {mountedTools.map((tool) => (
                      <Badge key={tool.id} tone="ok">
                        {tool.name}
                      </Badge>
                    ))}
                  </div>
                ) : (
                  <span className="text-[13px] text-ink-subtle">未挂载自定义工具</span>
                )}
              </div>
            </div>
          </DetailSection>
          </div>
          )}
        </div>
      )}
    </SlideDrawer>
  )
}
