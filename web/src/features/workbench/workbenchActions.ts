import type { QueryClient } from '@tanstack/react-query'

import { controlEngagement } from '@/api/engagements'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface QuickStartParams {
  queryClient: QueryClient
  engagementId: string
  status: string
  liftBudget: boolean
}

/** Start / resume / retry the engagement (and lift an exhausted budget when needed). */
export async function executeQuickStart({
  queryClient,
  engagementId,
  status,
  liftBudget,
}: QuickStartParams): Promise<void> {
  try {
    const resuming = ['PAUSED', 'FAILED', 'CANCELLED'].includes(status) || liftBudget
    const action = resuming ? 'resume' : 'start'
    if (liftBudget) {
      await controlEngagement(engagementId, action, { tokenBudget: 0 })
    } else {
      await controlEngagement(engagementId, action)
    }
    await queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
    await queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
    toast.success(
      liftBudget
        ? '已解除 Token 预算限制，任务继续执行'
        : status === 'FAILED' || status === 'CANCELLED'
          ? '任务已从断点继续执行'
          : action === 'resume'
            ? '任务已继续执行'
            : '任务已启动',
    )
  } catch (err) {
    toast.error(errorMessage(err, '启动任务失败'))
  }
}
