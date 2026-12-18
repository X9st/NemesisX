import { describe, expect, it } from 'vitest'

import { SseParser } from '@/lib/sse'

describe('SseParser 增量解析', () => {
  it('处理被网络分片截断的帧', () => {
    const parser = new SseParser()
    expect(parser.push('id: 1\nevent: checkpoint.created\ndata: {"a"')).toEqual([])
    expect(parser.push(':1}\n\n')).toEqual([
      { id: '1', event: 'checkpoint.created', data: '{"a":1}' },
    ])
  })

  it('处理 CRLF 行尾（含跨分片的 CRLF）', () => {
    const parser = new SseParser()
    const frames = parser.push('id: 2\r\nevent: ping\r\ndata: hi\r\n\r\n')
    expect(frames).toEqual([{ id: '2', event: 'ping', data: 'hi' }])

    const split = new SseParser()
    expect(split.push('data: a\r')).toEqual([])
    expect(split.push('\ndata: b\r\n\r\n')).toEqual([
      { id: null, event: null, data: 'a\nb' },
    ])
  })

  it('忽略注释行（: ping keepalive）', () => {
    const parser = new SseParser()
    expect(parser.push(': ping\n\n')).toEqual([])
    expect(parser.push(': keepalive\ndata: value\n\n')).toEqual([
      { id: null, event: null, data: 'value' },
    ])
  })

  it('一个分片内包含多个帧', () => {
    const parser = new SseParser()
    const frames = parser.push('data: 1\n\ndata: 2\n\n')
    expect(frames.map((frame) => frame.data)).toEqual(['1', '2'])
  })

  it('多行 data 用换行拼接', () => {
    const parser = new SseParser()
    expect(parser.push('data: line1\ndata: line2\n\n')).toEqual([
      { id: null, event: null, data: 'line1\nline2' },
    ])
  })

  it('flush 处理流结束时未闭合的帧', () => {
    const parser = new SseParser()
    expect(parser.push('id: 9\ndata: tail')).toEqual([])
    expect(parser.flush()).toEqual([{ id: '9', event: null, data: 'tail' }])
  })
})
