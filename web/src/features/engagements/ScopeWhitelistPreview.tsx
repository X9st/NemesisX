import { useMemo } from 'react'
import { ArrowDownToLine, ShieldCheck, TriangleAlert } from 'lucide-react'

import {
  extractScopeHosts,
  isIpHost,
} from '@/features/engagements/scopePreview'

interface ScopeWhitelistPreviewProps {
  target: string
  note: string
  onUseNoteHosts?: (hosts: string[]) => void
}

/**
 * Live preview of the allow-list hosts the Control Plane will derive from the
 * target text. Also guards against putting the real target only in the Agent
 * instruction field, which would otherwise be blocked by the safety gateway.
 */
export function ScopeWhitelistPreview({
  target,
  note,
  onUseNoteHosts,
}: ScopeWhitelistPreviewProps) {
  const targetHosts = useMemo(() => extractScopeHosts(target), [target])
  const noteHosts = useMemo(() => extractScopeHosts(note), [note])
  const hasTargetText = target.trim().length > 0
  const targetEmptyWarning = hasTargetText && targetHosts.length === 0
  const noteHostsHint = targetHosts.length === 0 && noteHosts.length > 0

  if (targetHosts.length === 0 && !targetEmptyWarning && !noteHostsHint) {
    return null
  }

  return (
    <div className="flex flex-col gap-1.5 text-[12px] leading-relaxed">
      {targetHosts.length > 0 ? (
        <div
          data-testid="scope-preview"
          className="flex flex-wrap items-center gap-1.5"
        >
          <span className="inline-flex shrink-0 items-center gap-1 text-ink-muted">
            <ShieldCheck className="size-3.5 shrink-0 text-ok" aria-hidden="true" />
            已识别放行范围：
          </span>
          {targetHosts.map((host) => (
            <span
              key={host}
              data-testid="scope-preview-host"
              title={
                isIpHost(host)
                  ? `精确 IP：${host}`
                  : `含子域名通配：*.${host}`
              }
              className="inline-block max-w-full truncate rounded-md border border-line bg-panel-raised px-1.5 py-0.5 font-mono text-[12px] leading-none text-ink"
            >
              {host}
            </span>
          ))}
        </div>
      ) : null}

      {targetEmptyWarning ? (
        <p
          data-testid="scope-preview-empty"
          role="status"
          className="flex items-center gap-1.5 text-warn"
        >
          <TriangleAlert className="size-3.5 shrink-0" aria-hidden="true" />
          未识别到有效放行范围：请输入 URL、域名或 IP
        </p>
      ) : null}

      {noteHostsHint ? (
        <div
          data-testid="scope-note-hosts-hint"
          role="status"
          className="flex flex-wrap items-center gap-x-1.5 gap-y-1 rounded-md border border-warn/30 bg-warn/10 px-2 py-1.5 text-warn"
        >
          <TriangleAlert className="size-3.5 shrink-0" aria-hidden="true" />
          <span className="min-w-0 flex-1">
            任务指令与规则中识别到 {noteHosts.join('、')}，但白名单范围为空，任务启动后可能被安全网关拦截
          </span>
          {onUseNoteHosts ? (
            <button
              type="button"
              data-testid="scope-autofill-button"
              onClick={() => onUseNoteHosts(noteHosts)}
              className="inline-flex shrink-0 items-center gap-1 rounded-md border border-warn/40 bg-panel px-1.5 py-0.5 text-[12px] font-medium text-warn transition-colors duration-150 hover:bg-warn/15"
            >
              <ArrowDownToLine className="size-3" aria-hidden="true" />
              填入白名单范围
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
