import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { TokenUsage } from '@/components/ui/TokenUsage'

describe('TokenUsage 灰标黑字三段式', () => {
  it('标签与分隔点为 slate-500，数字为 slate-900 medium，单行等宽数字', () => {
    render(
      <TokenUsage
        usage={{ prompt_tokens: 184_300, cached_tokens: 60_000, completion_tokens: 1_200_000 }}
      />,
    )
    const root = screen.getByLabelText('入 184.3K · 缓 60K · 出 1.2M')
    expect(root).toHaveClass('whitespace-nowrap', 'tabular-nums')
    expect(root).toHaveAttribute('title', 'Token 用量：入 184.3K · 缓 60K · 出 1.2M')

    for (const label of ['入', '缓', '出']) {
      expect(within(root).getByText(label)).toHaveClass('text-slate-500')
    }
    for (const separator of within(root).getAllByText('·')) {
      expect(separator).toHaveClass('text-slate-500')
    }
    for (const value of ['184.3K', '60K', '1.2M']) {
      expect(within(root).getByText(value)).toHaveClass('text-slate-900', 'font-medium')
    }
  })
})
