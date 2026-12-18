import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/Button'
import { shortId } from '@/lib/format'
import { cn } from '@/components/ui/cn'
import type { TerminalEntry } from '@/stores/eventStore'

interface SandboxTerminalProps {
  chunks: readonly TerminalEntry[]
  onClear: () => void
}

const MAX_RENDERED_LINES = 600

export function SandboxTerminal({ chunks, onClear }: SandboxTerminalProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [follow, setFollow] = useState(true)

  useEffect(() => {
    if (!follow) {
      return
    }
    const element = containerRef.current
    if (element) {
      element.scrollTop = element.scrollHeight
    }
  }, [chunks.length, follow])

  const visible = chunks.slice(-MAX_RENDERED_LINES)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center gap-2 border-b border-line px-3 py-1.5">
        <span className="font-mono text-[11px] text-ink-subtle">
          沙箱输出 · {chunks.length} 行
        </span>
        <label className="ml-auto inline-flex items-center gap-1.5 text-[11px] text-ink-muted">
          <input
            type="checkbox"
            checked={follow}
            onChange={(event) => setFollow(event.target.checked)}
            className="accent-accent"
          />
          自动滚动
        </label>
        <Button size="sm" variant="ghost" onClick={onClear}>
          清空
        </Button>
      </div>
      <div
        ref={containerRef}
        className="min-h-0 flex-1 overflow-auto px-3 py-2 font-mono text-[11px] leading-relaxed"
      >
        {visible.length === 0 ? (
          <p className="text-ink-subtle">暂无沙箱输出。工具执行时的标准输出与错误输出会实时显示在这里。</p>
        ) : (
          visible.map((chunk) => (
            <div
              key={chunk.eventId}
              className={cn(
                'flex gap-2 break-all whitespace-pre-wrap',
                chunk.stream === 'stderr' ? 'text-danger' : 'text-ink-muted',
              )}
            >
              <span className="shrink-0 text-ink-subtle" title={chunk.task_id}>
                [{shortId(chunk.task_id, 8)}]
              </span>
              <span>{chunk.text}</span>
            </div>
          ))
        )}
      </div>
    </div>
  )
}
