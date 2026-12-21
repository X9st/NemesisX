import { CircleCheck, CircleExclamationPoint, Info, X } from 'lucide-react'

import { useToastStore, type ToastKind } from '@/stores/toastStore'
import { cn } from '@/components/ui/cn'

const KIND_CLASS: Record<ToastKind, string> = {
  info: 'border-line-strong bg-panel text-ink',
  success: 'border-ok/40 bg-panel text-ok',
  error: 'border-danger/40 bg-panel text-danger',
}

const KIND_ICON: Record<ToastKind, typeof Info> = {
  info: Info,
  success: CircleCheck,
  error: CircleExclamationPoint,
}

export function Toaster() {
  const toasts = useToastStore((state) => state.toasts)
  const dismiss = useToastStore((state) => state.dismiss)
  if (toasts.length === 0) {
    return null
  }
  return (
    <div
      aria-live="polite"
      aria-label="通知"
      className="workbench-light pointer-events-none fixed right-4 bottom-4 z-[60] flex w-80 flex-col gap-2"
    >
      {toasts.map((item) => {
        const Icon = KIND_ICON[item.kind]
        return (
          <div
            key={item.id}
            role="status"
            className={cn(
              'pointer-events-auto flex items-start gap-2 rounded-lg border px-3 py-2 text-xs shadow-lg',
              KIND_CLASS[item.kind],
            )}
          >
            <Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <p className="min-w-0 flex-1 break-words leading-relaxed">{item.text}</p>
            <button
              type="button"
              onClick={() => dismiss(item.id)}
              aria-label="关闭通知"
              className="shrink-0 rounded p-0.5 text-ink-subtle transition-colors duration-150 hover:text-ink"
            >
              <X className="size-3" aria-hidden="true" />
            </button>
          </div>
        )
      })}
    </div>
  )
}
