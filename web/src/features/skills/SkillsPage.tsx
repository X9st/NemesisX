import { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  BookOpen,
  CircleCheck,
  Clock,
  Copy,
  Eye,
  Pencil,
  Plus,
  Trash2,
  Upload,
  type LucideIcon,
} from 'lucide-react'

import { deleteSkill, listSkills, updateSkill } from '@/api/extensions'
import type { SkillOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { IconButton } from '@/components/ui/IconButton'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/ui/SectionHeader'
import { CenteredSpinner } from '@/components/ui/Spinner'
import { Switch } from '@/components/ui/Switch'
import { SkillDrawer, type SkillDrawerMode } from '@/features/skills/SkillDrawer'
import { SkillImportDrawer } from '@/features/skills/SkillImportDrawer'
import { usePermissions } from '@/hooks/usePermissions'
import { useWorkspaceId } from '@/hooks/useWorkspace'
import { errorMessage } from '@/lib/errors'
import { formatDateTime, formatRelativeTime } from '@/lib/format'
import { skillSourceLabel } from '@/lib/labels'
import { toast } from '@/stores/toastStore'

interface KpiCardProps {
  icon: LucideIcon
  label: string
  value: string
  hint: string
  compactValue?: boolean
}

function KpiCard({ icon: Icon, label, value, hint, compactValue = false }: KpiCardProps) {
  return (
    <div
      role="group"
      aria-label={label}
      className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-line bg-panel px-3.5 py-3"
    >
      <div className="flex items-center gap-1.5 text-[13px] text-ink-subtle">
        <Icon className="size-3.5 shrink-0 text-accent" aria-hidden="true" />
        <span>{label}</span>
      </div>
      <p
        className={
          compactValue
            ? 'truncate text-sm font-semibold text-ink'
            : 'font-mono text-xl leading-tight font-semibold text-ink tabular-nums'
        }
      >
        {value}
      </p>
      <p className="truncate text-[12px] text-ink-subtle">{hint}</p>
    </div>
  )
}

export function SkillsPage() {
  const workspaceId = useWorkspaceId()
  const queryClient = useQueryClient()
  const { can } = usePermissions()
  const canManage = can('extension:manage')

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [drawerMode, setDrawerMode] = useState<SkillDrawerMode>('create')
  const [activeSkill, setActiveSkill] = useState<SkillOut | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<SkillOut | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [togglingId, setTogglingId] = useState<string | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)

  const skillsQuery = useQuery({
    queryKey: ['skills', workspaceId],
    queryFn: () => listSkills(workspaceId ?? ''),
    enabled: Boolean(workspaceId),
  })

  const refresh = async (): Promise<void> => {
    await queryClient.invalidateQueries({ queryKey: ['skills', workspaceId] })
  }

  const openDrawer = (mode: SkillDrawerMode, skill: SkillOut | null): void => {
    setDrawerMode(mode)
    setActiveSkill(skill)
    setDrawerOpen(true)
  }

  const closeDrawer = (): void => {
    setDrawerOpen(false)
    setActiveSkill(null)
  }

  const onToggle = async (skill: SkillOut, next: boolean): Promise<void> => {
    if (!workspaceId) {
      return
    }
    setTogglingId(skill.id)
    setPageError(null)
    try {
      await updateSkill(workspaceId, skill.id, { is_enabled: next })
      await refresh()
      toast.success(next ? `已启用技能「${skill.name}」` : `已停用技能「${skill.name}」`)
    } catch (err) {
      setPageError(errorMessage(err, '更新技能状态失败'))
    } finally {
      setTogglingId(null)
    }
  }

  const onConfirmDelete = async (): Promise<void> => {
    if (!workspaceId || !deleteTarget) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteSkill(workspaceId, deleteTarget.id)
      await refresh()
      toast.success(`已删除技能「${deleteTarget.name}」`)
      setDeleteTarget(null)
    } catch (err) {
      setDeleteError(errorMessage(err, '删除技能失败'))
    } finally {
      setDeleting(false)
    }
  }

  const skills = skillsQuery.data ?? []
  const stats = useMemo(() => {
    let totalCalls = 0
    let recent: SkillOut | null = null
    let recentTimestamp = -1
    for (const item of skills) {
      totalCalls += item.call_count ?? 0
      if (item.last_used_at) {
        const timestamp = Date.parse(item.last_used_at)
        if (Number.isFinite(timestamp) && timestamp > recentTimestamp) {
          recentTimestamp = timestamp
          recent = item
        }
      }
    }
    return {
      total: skills.length,
      enabled: skills.filter((item) => item.is_enabled).length,
      totalCalls,
      recent,
    }
  }, [skills])

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex w-full flex-col gap-6 px-6 py-8 lg:px-10">
        <PageHeader
          title="技能库"
          description="维护可复用的外部渗透方法论与系统预置默认技能。启用的技能会在创建任务时默认挂载，并在规划与执行阶段以结构化方式注入 Agent 上下文。"
          actions={
            canManage ? (
              <>
                <Button
                  variant="secondary"
                  icon={<Upload className="size-3.5" aria-hidden="true" />}
                  onClick={() => setImportOpen(true)}
                >
                  导入技能
                </Button>
                <Button
                  variant="primary"
                  icon={<Plus className="size-3.5" aria-hidden="true" />}
                  onClick={() => openDrawer('create', null)}
                >
                  新建技能
                </Button>
              </>
            ) : null
          }
        />

        {workspaceId ? (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <KpiCard
              icon={BookOpen}
              label="技能总数"
              value={String(stats.total)}
              hint="含系统预置与自定义技能"
            />
            <KpiCard
              icon={CircleCheck}
              label="已启用"
              value={String(stats.enabled)}
              hint="新建任务时默认继承"
            />
            <KpiCard
              icon={Activity}
              label="累计调用次数"
              value={stats.totalCalls.toLocaleString()}
              hint="按任务加载去重统计"
            />
            <KpiCard
              icon={Clock}
              label="最近活跃技能"
              value={stats.recent ? stats.recent.name : '暂无调用'}
              hint={
                stats.recent?.last_used_at
                  ? `最近使用 ${formatRelativeTime(stats.recent.last_used_at)}`
                  : '尚未有任务加载技能'
              }
              compactValue
            />
          </div>
        ) : null}

        {pageError ? <Notice tone="danger">{pageError}</Notice> : null}
        {!canManage ? (
          <Notice tone="warn">当前角色对技能库仅具有只读权限，无法新建、导入或修改技能。</Notice>
        ) : null}

        {!workspaceId ? (
          <Notice tone="warn">尚未选择工作空间，请先在系统设置中创建或选择工作空间。</Notice>
        ) : null}

        {workspaceId && skillsQuery.isPending ? <CenteredSpinner label="正在加载技能库…" /> : null}
        {skillsQuery.isError ? (
          <Notice tone="danger">技能库加载失败：{errorMessage(skillsQuery.error)}</Notice>
        ) : null}
        {skillsQuery.isSuccess && skills.length === 0 ? (
          <EmptyState
            icon={<BookOpen className="size-[18px]" aria-hidden="true" />}
            title="还没有技能"
            description="导入 Markdown 技能或 ZIP 技能包，也可以直接新建技能，沉淀团队可复用的测试方法论。"
            action={
              canManage ? (
                <div className="flex items-center gap-2">
                  <Button size="sm" onClick={() => setImportOpen(true)}>
                    导入技能
                  </Button>
                  <Button size="sm" variant="primary" onClick={() => openDrawer('create', null)}>
                    新建技能
                  </Button>
                </div>
              ) : null
            }
          />
        ) : null}

        {skills.length > 0 ? (
          <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-panel">
            {skills.map((skill) => {
              const isBuiltin = skill.source_type === 'builtin'
              return (
                <li key={skill.id} className="flex flex-wrap items-start gap-3 px-4 py-3.5">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold text-ink">{skill.name}</h3>
                      {isBuiltin ? (
                        <Badge tone="neutral" className="px-1.5 text-[12px]">
                          内置
                        </Badge>
                      ) : (
                        <Badge tone={skill.source_type === 'manual' ? 'neutral' : 'accent'}>
                          {skillSourceLabel(skill.source_type)}
                        </Badge>
                      )}
                      {!skill.is_enabled ? <Badge tone="neutral">已停用</Badge> : null}
                    </div>
                    <p className="mt-1 line-clamp-2 text-[13px] leading-relaxed text-ink-muted">
                      {skill.description || '未填写描述'}
                    </p>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      {skill.tags.length === 0 ? (
                        <span className="text-[12px] text-ink-subtle">无标签</span>
                      ) : (
                        skill.tags.map((tag) => (
                          <Badge key={tag} tone="neutral" mono>
                            {tag}
                          </Badge>
                        ))
                      )}
                    </div>
                    <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-subtle">
                      <span className="inline-flex items-center gap-1">
                        <Activity className="size-3" aria-hidden="true" />
                        调用 {skill.call_count ?? 0} 次
                      </span>
                      <span aria-hidden="true">·</span>
                      <span>
                        最近使用{' '}
                        {skill.last_used_at ? (
                          <span title={formatDateTime(skill.last_used_at)}>
                            {formatRelativeTime(skill.last_used_at)}
                          </span>
                        ) : (
                          '尚未使用'
                        )}
                      </span>
                      <span aria-hidden="true">·</span>
                      <span>更新于 {formatDateTime(skill.updated_at)}</span>
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <Switch
                      checked={skill.is_enabled}
                      onChange={(next) => void onToggle(skill, next)}
                      label={skill.is_enabled ? `停用技能 ${skill.name}` : `启用技能 ${skill.name}`}
                      disabled={!canManage || togglingId === skill.id}
                    />
                    {isBuiltin ? (
                      <>
                        <IconButton
                          icon={Eye}
                          label={`查看技能 ${skill.name}`}
                          onClick={() => openDrawer('view', skill)}
                        />
                        {canManage ? (
                          <IconButton
                            icon={Copy}
                            label={`复制为自定义技能 ${skill.name}`}
                            onClick={() => openDrawer('copy', skill)}
                          />
                        ) : null}
                      </>
                    ) : canManage ? (
                      <>
                        <IconButton
                          icon={Pencil}
                          label={`编辑技能 ${skill.name}`}
                          onClick={() => openDrawer('edit', skill)}
                        />
                        <IconButton
                          icon={Trash2}
                          tone="danger"
                          label={`删除技能 ${skill.name}`}
                          onClick={() => {
                            setDeleteError(null)
                            setDeleteTarget(skill)
                          }}
                        />
                      </>
                    ) : null}
                  </div>
                </li>
              )
            })}
          </ul>
        ) : null}

        {workspaceId ? (
          <>
            <SkillDrawer
              open={drawerOpen}
              workspaceId={workspaceId}
              skill={activeSkill}
              mode={drawerMode}
              onClose={closeDrawer}
              onCopy={canManage ? (source) => openDrawer('copy', source) : undefined}
            />
            <SkillImportDrawer
              open={importOpen}
              workspaceId={workspaceId}
              onClose={() => setImportOpen(false)}
            />
          </>
        ) : null}

        <ConfirmDialog
          open={Boolean(deleteTarget)}
          title="删除技能"
          description={
            <>
              确定删除技能「
              <span className="font-medium text-ink">{deleteTarget?.name}</span>
              」吗？已绑定该技能的历史任务检查点仍保留快照记录，新任务将无法再挂载。
            </>
          }
          confirmLabel="确认删除"
          loading={deleting}
          error={deleteError}
          onConfirm={() => void onConfirmDelete()}
          onClose={() => {
            if (!deleting) {
              setDeleteTarget(null)
              setDeleteError(null)
            }
          }}
        />
      </div>
    </div>
  )
}
