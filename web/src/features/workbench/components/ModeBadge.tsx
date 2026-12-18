import { useState } from 'react'
import { CircleExclamationPoint, ShieldCheck, Zap } from 'lucide-react'

import { updateEngagement } from '@/api/engagements'
import type { EngagementOut } from '@/api/types'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { cn } from '@/components/ui/cn'
import { errorMessage } from '@/lib/errors'
import type { OperationMode } from '@/lib/enums'
import { toast } from '@/stores/toastStore'

interface ModeBadgeProps {
  engagementId: string
  mode: OperationMode
  canSwitch: boolean
  onChanged?: (engagement: EngagementOut) => void
}

export function ModeBadge({ engagementId, mode, canSwitch, onChanged }: ModeBadgeProps) {
  const [dialogOpen, setDialogOpen] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const active = mode === 'ACTIVE_VERIFY'

  const applyMode = async (next: OperationMode): Promise<void> => {
    setPending(true)
    setError(null)
    try {
      const updated = await updateEngagement(engagementId, { operation_mode: next })
      setDialogOpen(false)
      toast.success(next === 'ACTIVE_VERIFY' ? '已切换为主动验证模式' : '已切回只读模式')
      onChanged?.(updated)
    } catch (err) {
      setError(errorMessage(err, '模式切换失败'))
    } finally {
      setPending(false)
    }
  }

  const onToggle = (): void => {
    if (!canSwitch || pending) {
      return
    }
    if (active) {
      void applyMode('READ_ONLY')
    } else {
      setError(null)
      setDialogOpen(true)
    }
  }

  const switchHint = canSwitch ? undefined : '需要 engagement:switch_active_mode 权限'

  return (
    <div className="flex items-center gap-1.5">
      <span
        className={cn(
          'inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-[11px] font-medium',
          active
            ? 'border-warn/40 bg-warn/10 text-warn'
            : 'border-accent/40 bg-accent-soft text-accent',
        )}
        title={active ? '当前允许写入类请求' : '当前仅放行只读请求'}
      >
        {active ? (
          <Zap className="size-3" aria-hidden="true" />
        ) : (
          <ShieldCheck className="size-3" aria-hidden="true" />
        )}
        {active ? 'ACTIVE_VERIFY · 主动验证' : 'READ_ONLY · 只读'}
      </span>
      <button
        type="button"
        onClick={onToggle}
        disabled={!canSwitch || pending}
        title={switchHint}
        aria-label={active ? '切换为只读模式' : '切换为主动验证模式'}
        className={cn(
          'inline-flex h-7 items-center rounded-md border px-2 text-[11px] font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45',
          active
            ? 'border-line bg-panel-raised text-ink hover:border-line-strong'
            : 'border-warn/40 bg-warn/10 text-warn hover:bg-warn/20',
        )}
      >
        {active ? '切回只读' : '切换至主动验证'}
      </button>

      <Modal
        open={dialogOpen}
        title="切换为主动验证模式？"
        width="sm"
        onClose={() => {
          if (!pending) {
            setDialogOpen(false)
          }
        }}
        footer={
          <>
            <Button onClick={() => setDialogOpen(false)} disabled={pending}>
              取消
            </Button>
            <Button
              variant="danger"
              loading={pending}
              onClick={() => void applyMode('ACTIVE_VERIFY')}
            >
              确认切换
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3 text-xs leading-relaxed text-ink-muted">
          <p className="flex items-start gap-2 rounded-md border border-warn/30 bg-warn/10 px-3 py-2 text-warn">
            <CircleExclamationPoint className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            主动验证模式将允许 SafetyGateway 放行 POST / PUT / PATCH / DELETE
            等写入类请求，AI 可能修改目标系统的真实数据。
          </p>
          <p>请确认已获得目标的书面授权，并已配置合理的范围规则（Scope）与熔断策略。</p>
          <p>
            模式切换将写入不可篡改的审计日志（action: <span className="font-mono">engagement.mode_switched</span>
            ），切换后新发起的请求立即生效。
          </p>
          {error ? <p className="text-danger">{error}</p> : null}
        </div>
      </Modal>
    </div>
  )
}
