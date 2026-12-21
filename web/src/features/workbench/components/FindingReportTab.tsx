import type { FindingOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { ShortId } from '@/components/ui/ShortId'
import {
  findingStatusLabel,
  findingStatusTone,
  SEVERITY_LABEL,
  severityTone,
} from '@/lib/findingStatus'
import { formatRelativeTime } from '@/lib/format'
import { vulnClassLabel } from '@/lib/labels'
import { buildFindingReportMarkdown } from '@/features/workbench/findingReport'

interface FindingReportTabProps {
  finding: FindingOut
}

/** Unified five-section Chinese vulnerability report rendered in the inspector. */
export function FindingReportTab({ finding }: FindingReportTabProps) {
  const report = buildFindingReportMarkdown(finding)
  return (
    <div data-testid="finding-report" className="flex flex-col gap-4 p-4">
      <header className="flex flex-col gap-2 border-b border-line pb-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={severityTone(finding.severity)}>
            {SEVERITY_LABEL[finding.severity] ?? finding.severity}
          </Badge>
          <Badge tone={findingStatusTone(finding.status)}>
            {findingStatusLabel(finding.status)}
          </Badge>
          <Badge tone="neutral">{vulnClassLabel(finding.vuln_class)}</Badge>
          {finding.cvss_score !== null ? (
            <Badge tone="neutral" mono>
              CVSS {finding.cvss_score.toFixed(1)}
            </Badge>
          ) : null}
        </div>
        <h2 className="text-[18px] leading-snug font-semibold tracking-tight text-slate-900">
          {finding.title}
        </h2>
        <p className="flex flex-wrap items-center gap-x-1.5 text-[12px] text-slate-600">
          <span className="inline-flex items-center gap-1">
            漏洞
            <ShortId id={finding.id} label="漏洞 ID" />
          </span>
          <span aria-hidden="true">·</span>
          <span>更新于 {formatRelativeTime(finding.updated_at)}</span>
        </p>
      </header>
      <SanitizedMarkdown
        markdown={report}
        copyableCode
        className="text-[13px] leading-relaxed text-slate-800"
      />
    </div>
  )
}
