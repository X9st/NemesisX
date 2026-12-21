import { describe, expect, it } from 'vitest'

import { renderMarkdown, sanitizeHtml, splitMarkdownSegments } from '@/lib/markdown'

describe('Markdown 渲染与 DOMPurify 净化', () => {
  it('移除 script 标签并保留标题', () => {
    const html = renderMarkdown('# 标题\n\n<script>alert(1)</script>\n\n正文')
    expect(html).not.toContain('<script')
    expect(html).toContain('<h1>标题</h1>')
    expect(html).toContain('正文')
  })

  it('DOMPurify 移除事件处理器', () => {
    const html = sanitizeHtml('<img src="x" onerror="alert(1)"><p>安全</p>')
    expect(html).not.toContain('onerror')
    expect(html).toContain('<p>安全</p>')
  })

  it('移除 javascript: 链接', () => {
    const fromMarkdown = renderMarkdown('[点我](javascript:alert(1))')
    expect(fromMarkdown).not.toContain('javascript:')
    const fromHtml = sanitizeHtml('<a href="javascript:alert(1)">x</a>')
    expect(fromHtml).not.toContain('javascript:')
  })

  it('保留标题 / 列表 / 代码块 / 行内代码', () => {
    const html = renderMarkdown(
      '## 复测结论\n\n- 第一项\n- 第二项\n\n```js\nconst a = 1\n```\n\n使用 `payload` 字段',
    )
    expect(html).toContain('<h2>复测结论</h2>')
    expect(html).toContain('<ul>')
    expect(html).toContain('<li>第一项</li>')
    expect(html).toContain('<pre><code>const a = 1</code></pre>')
    expect(html).toContain('<code>payload</code>')
  })

  it('空内容返回空字符串', () => {
    expect(renderMarkdown('')).toBe('')
    expect(renderMarkdown(null)).toBe('')
  })

  it('拆分围栏代码块与正文，便于渲染一键复制按钮', () => {
    const segments = splitMarkdownSegments(
      '## 复现步骤\n\n```http\nGET /api HTTP/1.1\nHost: a\n```\n\n后续说明',
    )
    expect(segments.map((item) => item.type)).toEqual(['markdown', 'code', 'markdown'])
    expect(segments[1]).toMatchObject({
      language: 'http',
      content: 'GET /api HTTP/1.1\nHost: a',
    })
    expect(segments[2]?.content).toContain('后续说明')
  })
})
