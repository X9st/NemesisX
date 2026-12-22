import { PlanningConstraintSection } from '@/features/workbench/components/PlanningConstraintSection'
import { PlanningGoalSection } from '@/features/workbench/components/PlanningGoalSection'
import { PlanningScopeSection } from '@/features/workbench/components/PlanningScopeSection'

interface EngagementPlanningPanelProps {
  engagementId: string
}

export function EngagementPlanningPanel({ engagementId }: EngagementPlanningPanelProps) {
  return (
    <div
      data-testid="engagement-planning-panel"
      className="flex flex-col gap-5 text-[13px] text-slate-900"
    >
      <PlanningGoalSection engagementId={engagementId} />
      <PlanningConstraintSection engagementId={engagementId} />
      <PlanningScopeSection engagementId={engagementId} />
    </div>
  )
}
