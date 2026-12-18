import { useEffect, useMemo, useRef, useState } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'

import { Badge } from '@/components/ui/Badge'
import { Input } from '@/components/ui/Field'
import { ShortId } from '@/components/ui/ShortId'
import { cn } from '@/components/ui/cn'
import { formatBytes, formatDuration, formatTime } from '@/lib/format'
import { blockReasonLabel } from '@/lib/labels'
import type { TrafficEntry } from '@/stores/eventStore'

const ROW_HEIGHT = 28

interface TrafficTableProps {
  rows: readonly TrafficEntry[]
}

export function TrafficTable({ rows }: TrafficTableProps) {
  const [filter, setFilter] = useState('')
  const [follow, setFollow] = useState(true)
  const parentRef = useRef<HTMLDivElement>(null)

  const filtered = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    if (!needle) {
      return rows
    }
    return rows.filter((row) =>
      `${row.method} ${row.url} ${row.status_code} ${row.block_reason ?? ''} ${blockReasonLabel(row.block_reason)}`
        .toLowerCase()
        .includes(needle),
    )
  }, [rows, filter])

  const virtualizer = useVirtualizer({
    count: filtered.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 10,
  })

  useEffect(() => {
    if (!follow) {
      return
    }
    const element = parentRef.current
    if (element) {
      element.scrollTop = element.scrollHeight
    }
  }, [filtered.length, follow])

  const virtualItems = virtualizer.getVirtualItems()

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line px-3 py-1.5">
        <Input
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="过滤 URL / 方法 / 状态码 / 拦截原因…"
          aria-label="过滤流量"
          className="h-7 max-w-xs text-[11px]"
        />
        <span className="font-mono text-[11px] text-ink-subtle">
          {filtered.length}/{rows.length}
        </span>
        <label className="ml-auto inline-flex items-center gap-1.5 text-[11px] text-ink-muted">
          <input
            type="checkbox"
            checked={follow}
            onChange={(event) => setFollow(event.target.checked)}
            className="accent-accent"
          />
          自动跟随最新
        </label>
      </div>

      <div className="flex shrink-0 items-center gap-2 border-b border-line bg-panel-raised px-3 py-1 font-mono text-[10px] text-ink-subtle">
        <span className="w-[72px] shrink-0">时间</span>
        <span className="w-[44px] shrink-0">方法</span>
        <span className="min-w-0 flex-1">URL</span>
        <span className="w-[44px] shrink-0 text-right">状态</span>
        <span className="w-[64px] shrink-0 text-right">延迟</span>
        <span className="w-[64px] shrink-0 text-right">大小</span>
        <span className="w-[150px] shrink-0">拦截原因</span>
      </div>

      <div ref={parentRef} className="min-h-0 flex-1 overflow-auto">
        {filtered.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-ink-subtle">
            {rows.length === 0 ? '暂无实时流量，等待安全护栏上报遥测…' : '没有匹配的流量记录'}
          </p>
        ) : (
          <div style={{ height: virtualizer.getTotalSize(), position: 'relative' }}>
            {virtualItems.map((item) => {
              const row = filtered[item.index]
              if (!row) {
                return null
              }
              return (
                <div
                  key={item.key}
                  data-testid="traffic-row"
                  style={{
                    position: 'absolute',
                    top: 0,
                    left: 0,
                    width: '100%',
                    height: item.size,
                    transform: `translateY(${item.start}px)`,
                  }}
                  className={cn(
                    'flex items-center gap-2 border-b border-line/60 px-3 font-mono text-[11px]',
                    row.block_reason ? 'bg-warn/10 text-warn' : 'text-ink-muted',
                  )}
                >
                  <span className="w-[72px] shrink-0 truncate text-ink-subtle">
                    {formatTime(row.timestamp)}
                  </span>
                  <span className="w-[44px] shrink-0 text-ink">{row.method}</span>
                  <span className="min-w-0 flex-1 truncate" title={row.url}>
                    {row.url}
                  </span>
                  <span
                    className={cn(
                      'w-[44px] shrink-0 text-right',
                      row.status_code >= 500
                        ? 'text-danger'
                        : row.status_code >= 400
                          ? 'text-warn'
                          : row.status_code >= 200 && row.status_code < 300
                            ? 'text-ok'
                            : 'text-ink-subtle',
                    )}
                  >
                    {row.status_code || '—'}
                  </span>
                  <span className="w-[64px] shrink-0 text-right">
                    {formatDuration(row.latency_ms)}
                  </span>
                  <span className="w-[64px] shrink-0 text-right">
                    {formatBytes(row.response_bytes)}
                  </span>
                  <span className="w-[150px] shrink-0 truncate">
                    {row.block_reason ? (
                      <Badge tone="warn" title={row.block_reason}>
                        {blockReasonLabel(row.block_reason)}
                      </Badge>
                    ) : row.evidence_sha256 ? (
                      <ShortId id={row.evidence_sha256} label="证据校验值" />
                    ) : (
                      '—'
                    )}
                  </span>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
