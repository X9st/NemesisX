import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import {
  submitIntervention,
  uploadEngagementAttachment,
} from '@/api/engagements'
import type { CheckpointOut } from '@/api/types'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/stores/toastStore'

interface UseInterventionSubmitOptions {
  engagementId: string
  workspaceId: string
  status: string
  activeBranch: string
  onAccepted: (checkpoint: CheckpointOut) => void
}

interface UseInterventionSubmitResult {
  submitting: boolean
  pendingInstruction: string | null
  onSubmit: (instruction: string, files: readonly File[]) => Promise<boolean>
}

function successMessageFor(status: string): string {
  if (status === 'DRAFT') {
    return '已携带指令启动任务'
  }
  if (status === 'FAILED' || status === 'CANCELLED') {
    return '已携带新指令重试任务'
  }
  if (status === 'COMPLETED') {
    return '指令已提交，任务已唤醒继续执行'
  }
  return '指令已提交，任务将继续执行'
}

/**
 * Uploads pending attachments first, then submits the human intervention.
 * Returns `false` (without clearing the composer) when upload or submit fails.
 */
export function useInterventionSubmit({
  engagementId,
  workspaceId,
  status,
  activeBranch,
  onAccepted,
}: UseInterventionSubmitOptions): UseInterventionSubmitResult {
  const queryClient = useQueryClient()
  const [submitting, setSubmitting] = useState(false)
  const [pendingInstruction, setPendingInstruction] = useState<string | null>(null)

  const onSubmit = async (
    instruction: string,
    files: readonly File[],
  ): Promise<boolean> => {
    setSubmitting(true)
    setPendingInstruction(instruction)
    try {
      const attachmentIds: string[] = []
      for (const file of files) {
        const uploaded = await uploadEngagementAttachment(engagementId, file)
        attachmentIds.push(uploaded.id)
      }
      const checkpoint = await submitIntervention(engagementId, {
        instruction,
        ...(status === 'DRAFT' ? {} : { branch_name: activeBranch }),
        ...(attachmentIds.length > 0 ? { attachment_ids: attachmentIds } : {}),
      })
      queryClient.setQueryData<CheckpointOut[]>(['checkpoints', engagementId], (current) => {
        const list = current ?? []
        return list.some((item) => item.id === checkpoint.id)
          ? list
          : [...list, checkpoint]
      })
      onAccepted(checkpoint)
      setPendingInstruction(null)
      await queryClient.invalidateQueries({ queryKey: ['checkpoints', engagementId] })
      await queryClient.invalidateQueries({ queryKey: ['engagement', engagementId] })
      await queryClient.invalidateQueries({ queryKey: ['engagements', workspaceId] })
      await queryClient.invalidateQueries({ queryKey: ['exploration-branches', engagementId] })
      const base = successMessageFor(status)
      toast.success(
        attachmentIds.length > 0 ? `${base}（含 ${attachmentIds.length} 个附件）` : base,
      )
      return true
    } catch (err) {
      toast.error(errorMessage(err, '发送指令失败'))
      return false
    } finally {
      setPendingInstruction(null)
      setSubmitting(false)
    }
  }

  return { submitting, pendingInstruction, onSubmit }
}
