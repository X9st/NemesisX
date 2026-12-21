import { describe, expect, it } from 'vitest'

import { formatCompactNumber, formatTokenUsage, tokenUsageParts } from '@/lib/format'

describe('Token 三段式格式化', () => {
  it('大数自动缩写为 K / M / B', () => {
    expect(formatCompactNumber(0)).toBe('0')
    expect(formatCompactNumber(999)).toBe('999')
    expect(formatCompactNumber(1_000)).toBe('1K')
    expect(formatCompactNumber(184_300)).toBe('184.3K')
    expect(formatCompactNumber(1_200_000)).toBe('1.2M')
  })

  it('统一输出 入 · 缓 · 出 三段式', () => {
    const parts = tokenUsageParts({
      prompt_tokens: 188_700,
      cached_tokens: 120_000,
      completion_tokens: 8_300,
      total_tokens: 197_000,
    })
    expect(parts).toEqual({
      input: '188.7K',
      cached: '120K',
      output: '8.3K',
      text: '入 188.7K · 缓 120K · 出 8.3K',
    })
    expect(
      formatTokenUsage({
        prompt_tokens: 184_300,
        cached_tokens: 60_000,
        completion_tokens: 1_200_000,
      }),
    ).toBe('入 184.3K · 缓 60K · 出 1.2M')
  })

  it('缺失 cached_tokens 默认为 0，并兼容 input_tokens / output_tokens 别名', () => {
    expect(formatTokenUsage({ prompt_tokens: 1200, completion_tokens: 300 })).toBe(
      '入 1.2K · 缓 0 · 出 300',
    )
    expect(
      tokenUsageParts({ input_tokens: 500, cached_tokens: 100, output_tokens: 50 }).text,
    ).toBe('入 500 · 缓 100 · 出 50')
    expect(formatTokenUsage(null)).toBe('入 0 · 缓 0 · 出 0')
  })
})
