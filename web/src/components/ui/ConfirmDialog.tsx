import type { ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Notice } from '@/components/ui/Notice'

interface ConfirmDialogProps {
  open: boolean
  title: string
  description: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  loading?: boolean
  confirmDisabled?: boolean
  error?: string | null
  width?: 'sm' | 'md'
  onConfirm: () => void
  onClose: () => void
  children?: ReactNode
}

/** Shared destructive-action confirmation dialog with warning styling. */
export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = '确认删除',
  cancelLabel = '取消',
  loading = false,
  confirmDisabled = false,
  error = null,
  width = 'sm',
  onConfirm,
  onClose,
  children,
}: ConfirmDialogProps) {
  return (
    <Modal
      open={open}
      title={title}
      width={width}
      onClose={() => {
        if (!loading) {
          onClose()
        }
      }}
      footer={
        <>
          <Button onClick={onClose} disabled={loading}>
            {cancelLabel}
          </Button>
          <Button
            variant="primary"
            loading={loading}
            disabled={confirmDisabled}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-danger/30 bg-danger/10 text-danger">
          <AlertTriangle className="size-[18px]" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1 text-sm leading-relaxed text-ink-muted">{description}</div>
      </div>
      {children ? <div className="mt-4">{children}</div> : null}
      {error ? (
        <div className="mt-3">
          <Notice tone="danger">{error}</Notice>
        </div>
      ) : null}
    </Modal>
  )
}
