import { useMutation, useQueryClient } from '@tanstack/react-query'

import { updateEngagement } from '@/api/engagements'
import type { EngagementOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { cn } from '@/components/ui/cn'
import { PlanningConstraintSection } from '@/features/workbench/components/PlanningConstraintSection'
import { PlanningGoalSection } from '@/features/workbench/components/PlanningGoalSection'
import { PlanningScopeSection } from '@/features/workbench/components/PlanningScopeSection'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface EngagementPlanningPanelProps {
  engagementId: string
  engagement?: EngagementOut
}

export function EngagementPlanningPanel({
  engagementId,
  engagement,
}: EngagementPlanningPanelProps) {
  const queryClient = useQueryClient()
  const safety = (engagement?.safety_policy ?? {}) as Record<string, unknown>
  const autoExpand = safety.auto_expand_scope === true
  const toggleAutoExpand = useMutation({
    mutationFn: (enabled: boolean) =>
      updateEngagement(engagementId, {
        safety_policy: { ...safety, auto_expand_scope: enabled },
      }),
    onSuccess: (_updated, enabled) => {
      toast.success(enabled ? '已开启自动扩展范围' : '已关闭自动扩展范围')
      void queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
    },
    onError: (err) => toast.error(errorMessage(err, '更新自动扩展范围失败')),
  })

  return (
    <div
      data-testid="engagement-planning-panel"
      className="flex flex-col gap-5 text-[13px] text-slate-900"
    >
      <p
        data-testid="planning-revision-hint"
        className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-[12px] leading-relaxed text-slate-600"
      >
        新增或修改将在下一轮规划生效；已完成任务新增目标将自动唤醒
      </p>

      <div className="flex items-start justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2.5">
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="text-[12px] font-medium text-slate-900">自动扩展测绘范围</span>
          <p className="text-[12px] leading-relaxed text-slate-600">
            开启后，测绘或工具发现的新主机在通过 DENY 范围规则与操作约束过滤后，会自动写入允许范围并热同步网关。
          </p>
        </div>
        <Button
          variant="ghost"
          role="switch"
          aria-checked={autoExpand}
          aria-label="自动扩展范围"
          disabled={!engagement || toggleAutoExpand.isPending}
          onClick={() => toggleAutoExpand.mutate(!autoExpand)}
          className={cn(
            'h-7 shrink-0 rounded-full border px-2 text-[12px]',
            autoExpand
              ? 'border-slate-900 bg-slate-900 text-white hover:bg-slate-800'
              : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-100',
          )}
        >
          {autoExpand ? '已开启' : '已关闭'}
        </Button>
      </div>

      <PlanningGoalSection engagementId={engagementId} />
      <PlanningConstraintSection engagementId={engagementId} />
      <PlanningScopeSection engagementId={engagementId} />
    </div>
  )
}
