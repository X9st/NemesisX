import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, LoaderCircle, Minus, X } from 'lucide-react'

import type { EngagementDeleteOptions, EngagementOut } from '@/api/types'
import { Notice } from '@/components/ui/Notice'
import { cn } from '@/components/ui/cn'

type CleanupKey = keyof EngagementDeleteOptions

interface CleanupItem {
  key: CleanupKey
  label: string
  description: string
}

const CLEANUP_ITEMS: readonly CleanupItem[] = [
  {
    key: 'delete_assets',
    label: '关联资产',
    description: '仅删除本任务独占资产；与其他任务共享的资产只解除关联，不会被误删。',
  },
  {
    key: 'delete_findings',
    label: '关联漏洞',
    description: '隐藏并清理本任务发现并记录的全部漏洞。',
  },
  {
    key: 'delete_playbooks',
    label: '关联复测脚本',
    description: '清理由本任务漏洞编译生成的复测脚本与验证配置。',
  },
  {
    key: 'delete_evidence',
    label: '漏洞证据与流量',
    description: '删除漏洞关联的 HTTP 证据快照、流量存档与提取结果。',
  },
  {
    key: 'delete_llm_logs',
    label: '模型调用记录',
    description: '删除本任务产生的模型调用日志与 Token 消耗记录。',
  },
]

function emptyOptions(): EngagementDeleteOptions {
  return {
    delete_assets: false,
    delete_findings: false,
    delete_playbooks: false,
    delete_evidence: false,
    delete_llm_logs: false,
  }
}

function allOptions(): EngagementDeleteOptions {
  return {
    delete_assets: true,
    delete_findings: true,
    delete_playbooks: true,
    delete_evidence: true,
    delete_llm_logs: true,
  }
}

interface DeleteEngagementDialogProps {
  open: boolean
  engagement?: EngagementOut | null
  engagements?: readonly EngagementOut[]
  loading?: boolean
  error?: string | null
  onClose: () => void
  onConfirm: (options: EngagementDeleteOptions) => void
}

/** Dedicated engagement deletion dialog with selective related-data cleanup. */
export function DeleteEngagementDialog({
  open,
  engagement = null,
  engagements,
  loading = false,
  error = null,
  onClose,
  onConfirm,
}: DeleteEngagementDialogProps) {
  const titleId = useId()
  const masterRef = useRef<HTMLInputElement>(null)
  const [options, setOptions] = useState<EngagementDeleteOptions>(emptyOptions)
  const targets = engagements && engagements.length > 0 ? [...engagements] : engagement ? [engagement] : []
  const targetKey = targets.map((item) => item.id).join('|')

  useEffect(() => {
    if (open) {
      setOptions(emptyOptions())
    }
  }, [open, targetKey])

  useEffect(() => {
    if (!open) {
      return
    }
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === 'Escape' && !loading) {
        onClose()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open, loading, onClose])

  const selectedCount = CLEANUP_ITEMS.filter((item) => options[item.key]).length
  const allSelected = selectedCount === CLEANUP_ITEMS.length
  const someSelected = selectedCount > 0 && !allSelected

  useEffect(() => {
    if (masterRef.current) {
      masterRef.current.indeterminate = someSelected
    }
  }, [someSelected, open])

  if (!open || targets.length === 0) {
    return null
  }

  const singleTarget = targets.length === 1
  const firstTarget = targets[0]

  const toggleAll = (): void => {
    setOptions(allSelected ? emptyOptions() : allOptions())
  }

  const toggleOne = (key: CleanupKey, checked: boolean): void => {
    setOptions((current) => ({ ...current, [key]: checked }))
  }

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-canvas/60 p-4 backdrop-blur-[3px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !loading) {
          onClose()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="workbench-light relative w-full max-w-[540px] overflow-hidden rounded-2xl bg-panel/95 p-5 shadow-[0_28px_90px_-32px_rgba(0,0,0,0.72)] backdrop-blur-xl"
      >
        <button
          type="button"
          aria-label="关闭对话框"
          disabled={loading}
          onClick={onClose}
          className="absolute top-4 right-4 flex size-8 items-center justify-center rounded-lg text-ink-subtle transition-colors duration-150 hover:bg-panel-raised hover:text-ink disabled:pointer-events-none disabled:opacity-40"
        >
          <X className="size-[18px]" aria-hidden="true" />
        </button>

        <div className="pr-9">
          <h2 id={titleId} className="text-lg leading-snug font-semibold tracking-tight text-ink">
            {singleTarget
              ? `确认删除任务「${firstTarget?.name ?? ''}」？`
              : `确认删除 ${targets.length} 个任务？`}
          </h2>
          <p className="mt-1.5 text-sm leading-relaxed text-ink-subtle">
            {singleTarget
              ? '删除后任务会从列表隐藏；下方勾选的关联数据将一并清理且不可恢复。'
              : '删除后所选任务会从列表隐藏；下方勾选的关联数据将一并清理且不可恢复。'}
          </p>
          {!singleTarget ? (
            <div className="mt-2 max-h-28 overflow-y-auto rounded-md border border-line/70 bg-canvas px-2.5 py-2 text-[13px] leading-relaxed text-ink-muted">
              {targets.map((target) => (
                <p key={target.id} className="truncate" title={target.name}>
                  {target.name}
                </p>
              ))}
            </div>
          ) : null}
        </div>

        <section
          aria-label="同时清理关联数据"
          className="mt-4 rounded-xl bg-panel-raised/65 p-3.5"
        >
          <p className="text-sm font-semibold text-ink">同时清理关联数据</p>
          <label className="mt-2.5 flex cursor-pointer items-center gap-2.5">
            <span className="relative inline-flex size-4 shrink-0 items-center justify-center">
              <input
                ref={masterRef}
                type="checkbox"
                aria-label="全部删除"
                checked={allSelected}
                disabled={loading}
                onChange={toggleAll}
                className={cn(
                  'size-4 cursor-pointer appearance-none rounded-[5px] border transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50',
                  allSelected || someSelected
                    ? 'border-accent bg-accent'
                    : 'border-line-strong bg-canvas',
                )}
              />
              {allSelected ? (
                <Check
                  className="pointer-events-none absolute size-3 text-accent-ink"
                  strokeWidth={3}
                  aria-hidden="true"
                />
              ) : someSelected ? (
                <Minus
                  className="pointer-events-none absolute size-3 text-accent-ink"
                  strokeWidth={3}
                  aria-hidden="true"
                />
              ) : null}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium text-ink">全部删除</span>
              <span className="mt-0.5 block text-[13px] leading-relaxed text-ink-subtle">
                一键勾选或取消下方全部清理项；共享资产只解除关联，不会被误删。
              </span>
            </span>
            <span className="shrink-0 text-[12px] text-ink-subtle tabular-nums">
              {selectedCount}/5
            </span>
          </label>

          <div className="mt-3 flex flex-col gap-3 border-t border-line/50 pt-3">
            {CLEANUP_ITEMS.map((item) => (
              <label key={item.key} className="flex cursor-pointer items-start gap-2.5">
                <span className="relative mt-0.5 inline-flex size-4 shrink-0 items-center justify-center">
                  <input
                    type="checkbox"
                    aria-label={item.label}
                    checked={options[item.key]}
                    disabled={loading}
                    onChange={(event) => toggleOne(item.key, event.target.checked)}
                    className="peer size-4 cursor-pointer appearance-none rounded-[5px] border border-line-strong bg-canvas transition-colors duration-150 checked:border-accent checked:bg-accent disabled:cursor-not-allowed disabled:opacity-50"
                  />
                  <Check
                    className="pointer-events-none absolute size-3 text-accent-ink opacity-0 transition-opacity duration-150 peer-checked:opacity-100"
                    strokeWidth={3}
                    aria-hidden="true"
                  />
                </span>
                <span className="min-w-0 flex-1">
                  <span
                    className={cn(
                      'block text-sm font-medium transition-colors duration-150',
                      options[item.key] ? 'text-ink' : 'text-ink-muted',
                    )}
                  >
                    {item.label}
                  </span>
                  <span className="mt-0.5 block text-[13px] leading-relaxed text-ink-subtle">
                    {item.description}
                  </span>
                </span>
              </label>
            ))}
          </div>
        </section>

        {error ? (
          <div className="mt-3">
            <Notice tone="danger">{error}</Notice>
          </div>
        ) : null}

        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={onClose}
            className="inline-flex h-9 items-center justify-center rounded-lg px-4 text-sm font-medium text-ink-muted transition-colors duration-150 hover:bg-panel-raised hover:text-ink disabled:cursor-not-allowed disabled:opacity-45"
          >
            取消
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => onConfirm(options)}
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-4 text-[13px] font-medium text-white transition-colors duration-150 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {loading ? (
              <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
            ) : null}
            删除
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
