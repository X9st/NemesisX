import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Search, ShieldCheck, Wrench, Zap } from 'lucide-react'

import { listBuiltinTools } from '@/api/extensions'
import type { BuiltinToolOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { Notice } from '@/components/ui/Notice'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { BuiltinToolDrawer } from '@/features/tools/BuiltinToolDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { errorMessage } from '@/lib/errors'

type ModeFilter = 'all' | 'readonly' | 'active'

const MODE_FILTERS: readonly { value: ModeFilter; label: string }[] = [
  { value: 'all', label: '全部模式' },
  { value: 'readonly', label: '只读可用' },
  { value: 'active', label: '需漏洞验证' },
]

interface BuiltinToolsTabProps {
  workspaceId: string
}

export function BuiltinToolsTab({ workspaceId }: BuiltinToolsTabProps) {
  const { can } = usePermissions()
  const canConfigure = can('workspace:update')
  const [query, setQuery] = useState('')
  const [modeFilter, setModeFilter] = useState<ModeFilter>('all')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [selected, setSelected] = useState<BuiltinToolOut | null>(null)

  const toolsQuery = useQuery({
    queryKey: ['builtin-tools', workspaceId],
    queryFn: () => listBuiltinTools(workspaceId),
  })

  const tools = toolsQuery.data ?? []

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return tools.filter((tool) => {
      if (modeFilter === 'readonly' && tool.requires_active_mode) {
        return false
      }
      if (modeFilter === 'active' && !tool.requires_active_mode) {
        return false
      }
      if (!needle) {
        return true
      }
      const haystack = [
        tool.name,
        tool.display_name,
        tool.description,
        tool.category,
        ...tool.bound_roles,
      ]
        .join(' ')
        .toLowerCase()
      return haystack.includes(needle)
    })
  }, [tools, query, modeFilter])

  const openTool = (tool: BuiltinToolOut): void => {
    setSelected(tool)
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    setSelected(null)
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-2">
          <h3 className="text-sm font-semibold text-slate-900">系统内置工具</h3>
          <span className="text-[13px] text-slate-600">
            共 {tools.length} 个内置工具
          </span>
          {query.trim() || modeFilter !== 'all' ? (
            <span className="text-[13px] text-slate-600">· 已筛选 {filtered.length} 个</span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative w-64">
            <Search
              className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-slate-600"
              aria-hidden="true"
            />
            <input
              type="search"
              aria-label="搜索内置工具"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索工具名、中文描述或绑定角色"
              className="h-9 w-full rounded-lg border border-slate-200 bg-white pr-3 pl-8 text-[13px] text-slate-900 transition-colors duration-150 placeholder:text-slate-500 hover:border-slate-300 focus:border-slate-400 focus:outline-none"
            />
          </div>
          <select
            aria-label="按安全模式筛选"
            value={modeFilter}
            onChange={(event) => setModeFilter(event.target.value as ModeFilter)}
            className="h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-[13px] text-slate-900 transition-colors duration-150 hover:border-slate-300 focus:border-slate-400 focus:outline-none"
          >
            {MODE_FILTERS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {toolsQuery.isPending ? <CenteredSpinner label="正在加载内置工具…" /> : null}
      {toolsQuery.isError ? (
        <Notice tone="danger">内置工具加载失败：{errorMessage(toolsQuery.error)}</Notice>
      ) : null}
      {toolsQuery.isSuccess && tools.length === 0 ? (
        <EmptyState
          icon={<Wrench className="size-[18px]" aria-hidden="true" />}
          title="暂无内置工具"
          description="编排器工具注册表尚未提供可展示的内置工具。"
        />
      ) : null}

      {filtered.length > 0 ? (
        <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((tool) => (
            <li key={tool.name} className="min-w-0">
              <button
                type="button"
                aria-label={`查看内置工具 ${tool.display_name}`}
                onClick={() => openTool(tool)}
                className="group flex h-full w-full flex-col gap-3 rounded-xl border border-slate-200/80 bg-white p-3.5 text-left transition-colors duration-150 hover:border-slate-300 hover:bg-slate-50"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-sm font-semibold text-slate-900">
                        {tool.display_name}
                      </span>
                      <Badge tone="neutral" className="px-1.5 text-[12px]">
                        内置
                      </Badge>
                      {!tool.is_enabled ? (
                        <Badge tone="neutral" className="px-1.5 text-[12px]">
                          已停用
                        </Badge>
                      ) : null}
                    </div>
                    <p className="mt-1 truncate text-[12px] text-slate-600">
                      {tool.name} · {tool.category}
                    </p>
                  </div>
                  <span className="shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 text-[12px] whitespace-nowrap text-slate-600 tabular-nums">
                    调用 {tool.call_count} 次
                  </span>
                </div>

                <p className="line-clamp-2 min-h-[2.75rem] text-[13px] leading-relaxed text-slate-700">
                  {tool.description}
                </p>

                <div className="mt-auto flex flex-wrap items-center gap-1.5">
                  {tool.bound_roles.map((role) => (
                    <Badge key={role} tone="neutral" className="px-1.5 text-[12px]">
                      {role}
                    </Badge>
                  ))}
                  {tool.requires_active_mode ? (
                    <Badge tone="neutral" className="px-1.5 text-[12px]">
                      <Zap className="size-3" aria-hidden="true" />
                      需漏洞验证
                    </Badge>
                  ) : (
                    <Badge tone="neutral" className="px-1.5 text-[12px]">
                      <ShieldCheck className="size-3" aria-hidden="true" />
                      只读可用
                    </Badge>
                  )}
                </div>
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      {toolsQuery.isSuccess && tools.length > 0 && filtered.length === 0 ? (
        <EmptyState
          icon={<Search className="size-[18px]" aria-hidden="true" />}
          title="没有匹配的内置工具"
          description="调整搜索关键词或安全模式筛选条件后再试。"
        />
      ) : null}

      <BuiltinToolDrawer
        open={drawerOpen}
        workspaceId={workspaceId}
        tool={selected}
        canEdit={canConfigure}
        onClose={closeDrawer}
      />
    </div>
  )
}
