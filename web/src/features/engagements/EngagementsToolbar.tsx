import { FolderOpen, Plus, Search } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Input, Select } from '@/components/ui/Field'
import { engagementStatusLabel } from '@/components/ui/StatusPill'
import { ENGAGEMENT_STATUSES, OPERATION_MODES } from '@/lib/enums'
import { operationModeLabel } from '@/lib/labels'

interface EngagementsToolbarProps {
  search: string
  statusFilter: string
  modeFilter: string
  total: number
  canManage: boolean
  onSearchChange: (value: string) => void
  onStatusChange: (value: string) => void
  onModeChange: (value: string) => void
  onImport: () => void
  onCreate: () => void
}

export function EngagementsToolbar({
  search,
  statusFilter,
  modeFilter,
  total,
  canManage,
  onSearchChange,
  onStatusChange,
  onModeChange,
  onImport,
  onCreate,
}: EngagementsToolbarProps) {
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-panel px-3 py-2.5">
      <div className="relative min-w-56 max-w-sm flex-1">
        <Search
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-subtle"
          aria-hidden="true"
        />
        <Input
          aria-label="搜索渗透任务"
          value={search}
          onChange={(event) => onSearchChange(event.target.value)}
          placeholder="搜索任务名称、目标、描述或 ID…"
          className="pl-9!"
        />
      </div>
      <Select
        aria-label="按状态筛选"
        value={statusFilter}
        onChange={(event) => onStatusChange(event.target.value)}
        className="w-36!"
      >
        <option value="">全部状态</option>
        {ENGAGEMENT_STATUSES.map((status) => (
          <option key={status} value={status}>
            {engagementStatusLabel(status)}
          </option>
        ))}
      </Select>
      <Select
        aria-label="按验证模式筛选"
        value={modeFilter}
        onChange={(event) => onModeChange(event.target.value)}
        className="w-40!"
      >
        <option value="">全部模式</option>
        {OPERATION_MODES.map((mode) => (
          <option key={mode} value={mode}>
            {operationModeLabel(mode)}
          </option>
        ))}
      </Select>
      <span className="ml-1 font-mono text-[13px] text-ink-subtle">共 {total} 条</span>
      {canManage ? (
        <div className="ml-auto flex items-center gap-2">
          <Button
            icon={<FolderOpen className="size-3.5" aria-hidden="true" />}
            onClick={onImport}
          >
            导入任务包
          </Button>
          <Button
            variant="primary"
            icon={<Plus className="size-3.5" aria-hidden="true" />}
            onClick={onCreate}
          >
            新建渗透任务
          </Button>
        </div>
      ) : null}
    </div>
  )
}
