import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count }: { count: number }) => ({
    getTotalSize: () => count * 28,
    getVirtualItems: () =>
      Array.from({ length: count }, (_, index) => ({
        index,
        key: index,
        start: index * 28,
        size: 28,
      })),
    scrollToIndex: () => undefined,
    measureElement: () => undefined,
  }),
}))

import { TrafficTable } from '@/features/workbench/components/TrafficTable'
import type { TrafficEntry } from '@/stores/eventStore'

const rows: TrafficEntry[] = [
  {
    eventId: 'e1',
    timestamp: '2025-01-01T10:00:00Z',
    method: 'GET',
    url: 'https://target.example/api/orders',
    status_code: 200,
    latency_ms: 42,
    response_bytes: 512,
    block_reason: null,
    evidence_sha256: 'abc123def456',
    checkpoint_node_id: null,
  },
  {
    eventId: 'e2',
    timestamp: '2025-01-01T10:00:01Z',
    method: 'POST',
    url: 'https://target.example/api/orders',
    status_code: 403,
    latency_ms: 8,
    response_bytes: 0,
    block_reason: 'READ_ONLY_BLOCKED',
    evidence_sha256: null,
    checkpoint_node_id: null,
  },
]

describe('TrafficTable 虚拟滚动流量表', () => {
  it('渲染所有流量行并标记被拦截的请求', () => {
    render(<TrafficTable rows={rows} />)
    const rendered = screen.getAllByTestId('traffic-row')
    expect(rendered).toHaveLength(2)
    expect(screen.getByText('READ_ONLY_BLOCKED')).toBeInTheDocument()
    expect(screen.getByText('POST')).toBeInTheDocument()
    expect(screen.getByText('200')).toBeInTheDocument()
    expect(screen.getByText('403')).toBeInTheDocument()
  })

  it('按关键字过滤流量（URL / 方法 / 状态码）', () => {
    render(<TrafficTable rows={rows} />)
    const filterInput = screen.getByLabelText('过滤流量')

    fireEvent.change(filterInput, { target: { value: 'POST' } })
    expect(screen.getAllByTestId('traffic-row')).toHaveLength(1)
    expect(screen.getByText('READ_ONLY_BLOCKED')).toBeInTheDocument()

    fireEvent.change(filterInput, { target: { value: 'not-found' } })
    expect(screen.queryAllByTestId('traffic-row')).toHaveLength(0)
    expect(screen.getByText('没有匹配的流量记录')).toBeInTheDocument()
  })

  it('无数据时展示等待遥测的空态', () => {
    render(<TrafficTable rows={[]} />)
    expect(screen.getByText(/暂无实时流量/)).toBeInTheDocument()
  })
})
