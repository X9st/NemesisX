import { useEffect, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'

import { cn } from '@/components/ui/cn'

interface SlideDrawerProps {
  open: boolean
  title: string
  description?: string
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  headerActions?: ReactNode
  widthClassName?: string
  /** Optional theme scope class, e.g. "workbench-light" for the light workbench. */
  surfaceClassName?: string
}

/**
 * Right-side full-height drawer (~1/3 viewport) with a fixed header, scrollable
 * body and sticky footer action bar. Used for all create/config flows.
 */
export function SlideDrawer({
  open,
  title,
  description,
  onClose,
  children,
  footer,
  headerActions,
  widthClassName,
  surfaceClassName,
}: SlideDrawerProps) {
  useEffect(() => {
    if (!open) {
      return undefined
    }
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = previousOverflow
    }
  }, [open, onClose])

  if (!open) {
    return null
  }

  return createPortal(
    <div className="fixed inset-0 z-[80] flex justify-end">
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-black/60 motion-safe:animate-[drawer-fade-in_160ms_ease-out]"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) {
            onClose()
          }
        }}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={cn(
          'workbench-light relative flex h-full w-full max-w-[92vw] flex-col border-l border-slate-200/80 bg-white shadow-2xl motion-safe:animate-[drawer-slide-in_200ms_ease-out]',
          'sm:w-[70vw] sm:max-w-[75vw] sm:min-w-[640px]',
          widthClassName,
          surfaceClassName,
        )}
      >
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold tracking-tight text-ink">{title}</h2>
            {description ? (
              <p className="mt-1 text-sm leading-relaxed text-ink-muted">{description}</p>
            ) : null}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {headerActions}
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭抽屉"
              className="flex size-8 shrink-0 items-center justify-center rounded-md text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink"
            >
              <X className="size-[18px]" aria-hidden="true" />
            </button>
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">{children}</div>
        {footer ? (
          <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-line bg-panel px-5 py-3">
            {footer}
          </footer>
        ) : null}
      </aside>
    </div>,
    document.body,
  )
}
