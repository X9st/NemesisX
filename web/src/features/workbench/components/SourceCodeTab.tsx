import type { CheckpointOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'

function readString(source: Record<string, unknown> | null, keys: readonly string[]): string | null {
  if (!source) {
    return null
  }
  for (const key of keys) {
    const value = source[key]
    if (typeof value === 'string' && value.trim()) {
      return value
    }
  }
  return null
}

interface SourceCodeTabProps {
  checkpoint: CheckpointOut | null
  sourceCodeRef: Record<string, unknown> | null
}

export function SourceCodeTab({ checkpoint, sourceCodeRef }: SourceCodeTabProps) {
  const refCode = readString(sourceCodeRef, ['content', 'code', 'snippet'])
  const refPath = readString(sourceCodeRef, ['path', 'file_path', 'file', 'repo_url', 'repo'])
  const refBranch = readString(sourceCodeRef, ['branch', 'ref', 'commit'])

  const payloadCode = checkpoint
    ? readString(checkpoint.payload, ['source', 'code', 'snippet'])
    : null
  const hypothesis = checkpoint
    ? readString(checkpoint.payload, ['hypothesis', 'hypothesis_md', 'source_hypothesis'])
    : null

  const code = refCode ?? payloadCode
  const path = refPath ?? (checkpoint ? readString(checkpoint.payload, ['file_path', 'file', 'path']) : null)

  if (!code && !hypothesis && !path) {
    return (
      <div className="p-3">
        <EmptyState
          title="没有关联源码"
          description="灰盒战役中，Tree-sitter 提取的路由、鉴权与高危 Sink 假设会显示在这里。可在创建战役时提供 source_code_ref。"
        />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-3 p-3">
      {(path || refBranch) && (
        <div className="flex flex-wrap items-center gap-1.5">
          {path ? (
            <Badge tone="accent" mono>
              {path}
            </Badge>
          ) : null}
          {refBranch ? (
            <Badge tone="neutral" mono>
              {refBranch}
            </Badge>
          ) : null}
        </div>
      )}

      {hypothesis ? (
        <section>
          <h3 className="text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">
            SAST 假设
          </h3>
          <div className="mt-2 rounded-md border border-line bg-canvas p-3">
            <SanitizedMarkdown markdown={hypothesis} emptyText="—" />
          </div>
        </section>
      ) : null}

      {code ? (
        <section>
          <h3 className="text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">
            源码片段
          </h3>
          <pre className="mt-2 max-h-96 overflow-auto rounded-md border border-line bg-canvas p-3 font-mono text-[11px] leading-relaxed text-ink-muted">
            {code}
          </pre>
        </section>
      ) : null}

      {sourceCodeRef ? (
        <section>
          <h3 className="text-[11px] font-semibold tracking-wide text-ink-subtle uppercase">
            source_code_ref
          </h3>
          <div className="mt-2">
            <JsonBlock value={sourceCodeRef} maxHeightClass="max-h-40" copyable />
          </div>
        </section>
      ) : null}
    </div>
  )
}
