import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Pencil, Trash2, X } from 'lucide-react'

import {
  createEngagementGoal,
  deleteEngagementGoal,
  listEngagementGoals,
  updateEngagementGoal,
} from '@/api/engagements'
import type { EngagementGoalOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Field, Input, Select } from '@/components/ui/Field'
import { IconButton } from '@/components/ui/IconButton'
import { cn } from '@/components/ui/cn'
import {
  GOAL_STATUS_CLASS,
  GOAL_STATUS_LABEL,
} from '@/features/workbench/components/planningPanelUtils'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface PlanningGoalSectionProps {
  engagementId: string
}

export function PlanningGoalSection({ engagementId }: PlanningGoalSectionProps) {
  const queryClient = useQueryClient()
  const goalsQuery = useQuery({
    queryKey: ['engagement-goals', engagementId],
    queryFn: () => listEngagementGoals(engagementId),
    enabled: Boolean(engagementId),
  })
  const [goalTitle, setGoalTitle] = useState('')
  const [goalVulnClass, setGoalVulnClass] = useState('')
  const [editingGoalId, setEditingGoalId] = useState<string | null>(null)
  const [editGoalTitle, setEditGoalTitle] = useState('')
  const [editGoalVulnClass, setEditGoalVulnClass] = useState('')
  const [editGoalStatus, setEditGoalStatus] = useState<EngagementGoalOut['status']>('PENDING')
  const [editGoalEvidence, setEditGoalEvidence] = useState('')

  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ['engagement-goals', engagementId] })

  const createGoal = useMutation({
    mutationFn: () =>
      createEngagementGoal(engagementId, {
        title: goalTitle.trim(),
        vuln_class: goalVulnClass.trim() || null,
      }),
    onSuccess: () => {
      setGoalTitle('')
      setGoalVulnClass('')
      toast.success('已新增目标')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '新增目标失败')),
  })
  const updateGoal = useMutation({
    mutationFn: (goalId: string) =>
      updateEngagementGoal(engagementId, goalId, {
        title: editGoalTitle.trim(),
        vuln_class: editGoalVulnClass.trim() || null,
        status: editGoalStatus,
        evidence_summary: editGoalEvidence.trim() || null,
      }),
    onSuccess: () => {
      setEditingGoalId(null)
      toast.success('目标已更新')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '更新目标失败')),
  })
  const removeGoal = useMutation({
    mutationFn: (goalId: string) => deleteEngagementGoal(engagementId, goalId),
    onSuccess: () => {
      toast.success('目标已删除')
      void refresh()
    },
    onError: (err) => toast.error(errorMessage(err, '删除目标失败')),
  })

  const goals = goalsQuery.data ?? []
  const startEdit = (goal: EngagementGoalOut) => {
    setEditingGoalId(goal.id)
    setEditGoalTitle(goal.title)
    setEditGoalVulnClass(goal.vuln_class ?? '')
    setEditGoalStatus(goal.status)
    setEditGoalEvidence(goal.evidence_summary ?? '')
  }

  return (
    <section aria-label="目标管理" className="flex flex-col gap-2.5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-col gap-0.5">
          <h3 className="text-[13px] font-semibold tracking-wide text-slate-900">目标管理</h3>
          <p className="text-[12px] leading-relaxed text-slate-600">
            最终目标会按状态结构化注入 Planner 与 Worker 提示词；新增或修改将在下一轮规划生效。
          </p>
        </div>
        <span className="shrink-0 text-[12px] text-slate-600 tabular-nums">
          共 {goals.length} 条
        </span>
      </div>

      <div className="flex flex-col gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3 sm:flex-row sm:items-end">
        <Field label="新增最终目标" htmlFor="goal-new-title" className="min-w-0 flex-1">
          <Input
            id="goal-new-title"
            value={goalTitle}
            onChange={(event) => setGoalTitle(event.target.value)}
            placeholder="例如：验证订单接口 SQL 注入"
          />
        </Field>
        <Field label="漏洞类标签" htmlFor="goal-new-vuln" className="w-full sm:w-40">
          <Input
            id="goal-new-vuln"
            value={goalVulnClass}
            onChange={(event) => setGoalVulnClass(event.target.value)}
            placeholder="如 SQLi / 越权写"
          />
        </Field>
        <Button
          variant="primary"
          size="sm"
          loading={createGoal.isPending}
          disabled={!goalTitle.trim()}
          onClick={() => createGoal.mutate()}
        >
          添加目标
        </Button>
      </div>

      {goalsQuery.isPending ? (
        <p className="text-[13px] text-slate-600">正在加载目标…</p>
      ) : goalsQuery.isError ? (
        <p className="text-[13px] text-red-600">
          {errorMessage(goalsQuery.error, '加载目标失败')}
        </p>
      ) : goals.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-200 bg-white px-3.5 py-3 text-[13px] text-slate-600">
          尚未登记最终目标，可在上方快捷新增，或启动任务后由 Planner 自动拆解。
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {goals.map((goal) => {
            const editing = editingGoalId === goal.id
            return (
              <div
                key={goal.id}
                data-testid="goal-row"
                className="rounded-lg border border-slate-200 bg-white px-3 py-2.5"
              >
                {editing ? (
                  <div className="flex flex-col gap-2.5">
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <Field label="编辑目标标题" htmlFor={`goal-edit-title-${goal.id}`}>
                        <Input
                          id={`goal-edit-title-${goal.id}`}
                          value={editGoalTitle}
                          onChange={(event) => setEditGoalTitle(event.target.value)}
                        />
                      </Field>
                      <Field label="编辑漏洞类标签" htmlFor={`goal-edit-vuln-${goal.id}`}>
                        <Input
                          id={`goal-edit-vuln-${goal.id}`}
                          value={editGoalVulnClass}
                          onChange={(event) => setEditGoalVulnClass(event.target.value)}
                        />
                      </Field>
                      <Field label="编辑目标状态" htmlFor={`goal-edit-status-${goal.id}`}>
                        <Select
                          id={`goal-edit-status-${goal.id}`}
                          aria-label="编辑目标状态"
                          value={editGoalStatus}
                          onChange={(event) =>
                            setEditGoalStatus(
                              event.target.value as EngagementGoalOut['status'],
                            )
                          }
                        >
                          <option value="PENDING">待开始</option>
                          <option value="IN_PROGRESS">进行中</option>
                          <option value="ACHIEVED">已达成</option>
                          <option value="BLOCKED">已阻塞</option>
                        </Select>
                      </Field>
                      <Field label="编辑目标依据" htmlFor={`goal-edit-evidence-${goal.id}`}>
                        <Input
                          id={`goal-edit-evidence-${goal.id}`}
                          value={editGoalEvidence}
                          onChange={(event) => setEditGoalEvidence(event.target.value)}
                          placeholder="可选的验收或证据摘要"
                        />
                      </Field>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button
                        variant="primary"
                        size="sm"
                        loading={updateGoal.isPending}
                        disabled={!editGoalTitle.trim()}
                        icon={<Check className="size-3.5" aria-hidden="true" />}
                        onClick={() => updateGoal.mutate(goal.id)}
                      >
                        保存目标
                      </Button>
                      <Button
                        size="sm"
                        icon={<X className="size-3.5" aria-hidden="true" />}
                        onClick={() => setEditingGoalId(null)}
                      >
                        取消编辑
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[13px] font-medium text-slate-900">
                          {goal.title}
                        </span>
                        {goal.vuln_class ? (
                          <Badge tone="neutral" mono>
                            {goal.vuln_class}
                          </Badge>
                        ) : null}
                        <span
                          data-testid="goal-status"
                          className={cn(
                            'inline-flex items-center rounded-full px-1.5 py-0.5 text-[12px] leading-none font-medium',
                            GOAL_STATUS_CLASS[goal.status],
                          )}
                        >
                          {GOAL_STATUS_LABEL[goal.status]}
                        </span>
                      </div>
                      {goal.evidence_summary ? (
                        <p className="mt-1 text-[12px] leading-relaxed text-slate-600">
                          依据：{goal.evidence_summary}
                        </p>
                      ) : null}
                    </div>
                    <div className="flex shrink-0 items-center gap-0.5">
                      <IconButton
                        icon={Pencil}
                        label={`编辑目标 ${goal.title}`}
                        onClick={() => startEdit(goal)}
                      />
                      <IconButton
                        icon={Trash2}
                        tone="danger"
                        label={`删除目标 ${goal.title}`}
                        disabled={removeGoal.isPending}
                        onClick={() => removeGoal.mutate(goal.id)}
                      />
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}
