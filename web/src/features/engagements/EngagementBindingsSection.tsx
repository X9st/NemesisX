import { BookOpen, Plug, Terminal } from 'lucide-react'

import { Badge } from '@/components/ui/Badge'
import { cn } from '@/components/ui/cn'

export interface BindingOption {
  id: string
  name: string
  hint?: string
  badge?: string
}

interface BindingGroupProps {
  title: string
  icon: typeof BookOpen
  emptyText: string
  options: readonly BindingOption[]
  selectedIds: readonly string[]
  ariaPrefix: string
  onToggle: (id: string, checked: boolean) => void
  disabled?: boolean
}

function BindingGroup({
  title,
  icon: Icon,
  emptyText,
  options,
  selectedIds,
  ariaPrefix,
  onToggle,
  disabled = false,
}: BindingGroupProps) {
  const selected = new Set(selectedIds)
  return (
    <div className="flex flex-col gap-1.5">
      <span className="flex items-center gap-1.5 text-xs font-medium text-ink-muted">
        <Icon className="size-3.5 shrink-0" aria-hidden="true" />
        {title}
        <span className="text-[13px] font-normal text-ink-subtle">
          已选 {options.filter((item) => selected.has(item.id)).length}/{options.length}
        </span>
      </span>
      {options.length === 0 ? (
        <p className="rounded-md border border-dashed border-line px-2.5 py-2 text-[13px] text-ink-subtle">
          {emptyText}
        </p>
      ) : (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {options.map((option) => {
            const checked = selected.has(option.id)
            return (
              <label
                key={option.id}
                className={cn(
                  'flex cursor-pointer items-start gap-2 rounded-md border px-2.5 py-2 transition-colors duration-150',
                  checked
                    ? 'border-accent bg-accent-soft/50'
                    : 'border-line bg-canvas hover:border-line-strong',
                  disabled && 'cursor-not-allowed opacity-60',
                )}
              >
                <input
                  type="checkbox"
                  className="mt-0.5 size-3.5 shrink-0 accent-[var(--accent)]"
                  checked={checked}
                  disabled={disabled}
                  aria-label={`${ariaPrefix} ${option.name}`}
                  onChange={(event) => onToggle(option.id, event.target.checked)}
                />
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5">
                    <span className="truncate text-[13px] font-medium text-ink">{option.name}</span>
                    {option.badge ? (
                      <Badge tone="neutral" className="shrink-0 px-1.5 text-[12px]">
                        {option.badge}
                      </Badge>
                    ) : null}
                  </span>
                  {option.hint ? (
                    <span className="mt-0.5 block truncate text-[12px] text-ink-subtle">
                      {option.hint}
                    </span>
                  ) : null}
                </span>
              </label>
            )
          })}
        </div>
      )}
    </div>
  )
}

interface EngagementBindingsSectionProps {
  loading: boolean
  skills: readonly BindingOption[]
  mcpServers: readonly BindingOption[]
  customTools: readonly BindingOption[]
  selectedSkillIds: readonly string[]
  selectedMcpIds: readonly string[]
  selectedToolIds: readonly string[]
  onToggleSkill: (id: string, checked: boolean) => void
  onToggleMcp: (id: string, checked: boolean) => void
  onToggleTool: (id: string, checked: boolean) => void
}

/** "挂载技能" + "挂载 MCP / 工具" multi-selects inside the advanced section. */
export function EngagementBindingsSection({
  loading,
  skills,
  mcpServers,
  customTools,
  selectedSkillIds,
  selectedMcpIds,
  selectedToolIds,
  onToggleSkill,
  onToggleMcp,
  onToggleTool,
}: EngagementBindingsSectionProps) {
  return (
    <div className="flex flex-col gap-4 border-t border-line pt-3">
      <div className="flex flex-col gap-1">
        <span className="text-xs font-semibold text-ink">挂载技能</span>
        <p className="text-[13px] leading-relaxed text-ink-subtle">
          默认勾选工作空间已启用的技能；技能正文将注入规划与执行 Agent 的系统提示词。
        </p>
      </div>
      <BindingGroup
        title="技能"
        icon={BookOpen}
        emptyText={loading ? '正在加载技能…' : '工作空间暂无可挂载的已启用技能'}
        options={skills}
        selectedIds={selectedSkillIds}
        ariaPrefix="挂载技能"
        onToggle={onToggleSkill}
        disabled={loading}
      />

      <div className="flex flex-col gap-1">
        <span className="text-xs font-semibold text-ink">挂载 MCP / 工具</span>
        <p className="text-[13px] leading-relaxed text-ink-subtle">
          默认勾选工作空间已启用的 MCP 服务与自定义工具；标记「仅主动验证模式可用」的工具在只读任务中会被自动屏蔽。
        </p>
      </div>
      <BindingGroup
        title="MCP 服务"
        icon={Plug}
        emptyText={loading ? '正在加载 MCP 服务…' : '工作空间暂无已启用的 MCP 服务'}
        options={mcpServers}
        selectedIds={selectedMcpIds}
        ariaPrefix="挂载 MCP"
        onToggle={onToggleMcp}
        disabled={loading}
      />
      <BindingGroup
        title="自定义工具"
        icon={Terminal}
        emptyText={loading ? '正在加载自定义工具…' : '工作空间暂无已启用的自定义工具'}
        options={customTools}
        selectedIds={selectedToolIds}
        ariaPrefix="挂载工具"
        onToggle={onToggleTool}
        disabled={loading}
      />
    </div>
  )
}
