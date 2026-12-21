import DOMPurify from 'dompurify'

/**
 * Minimal, dependency-free Markdown → HTML renderer for AI generated content
 * (finding descriptions, remediation, side-question answers, thought chains).
 * Every produced string MUST pass through DOMPurify before reaching the DOM.
 */

const ALLOWED_TAGS = [
  'h1',
  'h2',
  'h3',
  'h4',
  'h5',
  'h6',
  'p',
  'br',
  'hr',
  'ul',
  'ol',
  'li',
  'strong',
  'em',
  'del',
  'code',
  'pre',
  'blockquote',
  'a',
  'span',
]

const ALLOWED_ATTR = ['href', 'title', 'rel']

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function renderInline(raw: string): string {
  const codeSpans: string[] = []
  let out = escapeHtml(raw)
  out = out.replace(/`([^`]+)`/g, (_match, code: string) => {
    codeSpans.push(code)
    return `\u0000CODE${codeSpans.length - 1}\u0000`
  })
  out = out.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_match, label: string, url: string) => {
    const href = /^javascript:/i.test(url.trim()) ? '#' : url
    return `<a href="${href}" rel="noopener noreferrer">${label}</a>`
  })
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  out = out.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
  out = out.replace(/~~([^~]+)~~/g, '<del>$1</del>')
  out = out.replace(/\u0000CODE(\d+)\u0000/g, (_match, index: string) => {
    const code = codeSpans[Number(index)] ?? ''
    return `<code>${code}</code>`
  })
  return out
}

/** Convert Markdown source into un-sanitized HTML (internal only). */
export function markdownToHtml(markdown: string): string {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')
  const html: string[] = []
  let paragraph: string[] = []
  let listType: 'ul' | 'ol' | null = null
  let inCode = false
  let codeLines: string[] = []

  const flushParagraph = (): void => {
    if (paragraph.length > 0) {
      html.push(`<p>${renderInline(paragraph.join(' '))}</p>`)
      paragraph = []
    }
  }
  const closeList = (): void => {
    if (listType) {
      html.push(`</${listType}>`)
      listType = null
    }
  }

  for (const line of lines) {
    if (inCode) {
      if (/^\s*```/.test(line)) {
        html.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
        codeLines = []
        inCode = false
      } else {
        codeLines.push(line)
      }
      continue
    }
    if (/^\s*```/.test(line)) {
      flushParagraph()
      closeList()
      inCode = true
      codeLines = []
      continue
    }
    if (line.trim() === '') {
      flushParagraph()
      closeList()
      continue
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line)
    if (heading) {
      flushParagraph()
      closeList()
      const level = heading[1].length
      html.push(`<h${level}>${renderInline(heading[2])}</h${level}>`)
      continue
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) {
      flushParagraph()
      closeList()
      html.push('<hr />')
      continue
    }
    const unordered = /^\s*[-*+]\s+(.*)$/.exec(line)
    if (unordered) {
      flushParagraph()
      if (listType !== 'ul') {
        closeList()
        html.push('<ul>')
        listType = 'ul'
      }
      html.push(`<li>${renderInline(unordered[1])}</li>`)
      continue
    }
    const ordered = /^\s*\d+\.\s+(.*)$/.exec(line)
    if (ordered) {
      flushParagraph()
      if (listType !== 'ol') {
        closeList()
        html.push('<ol>')
        listType = 'ol'
      }
      html.push(`<li>${renderInline(ordered[1])}</li>`)
      continue
    }
    const quote = /^\s*>\s?(.*)$/.exec(line)
    if (quote) {
      flushParagraph()
      closeList()
      html.push(`<blockquote>${renderInline(quote[1])}</blockquote>`)
      continue
    }
    closeList()
    paragraph.push(line.trim())
  }
  if (inCode) {
    html.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
  }
  flushParagraph()
  closeList()
  return html.join('\n')
}

export function sanitizeHtml(html: string): string {
  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS,
    ALLOWED_ATTR,
    ALLOW_DATA_ATTR: false,
  })
}

/** Markdown → sanitized HTML string safe for `dangerouslySetInnerHTML`. */
export function renderMarkdown(markdown: string | null | undefined): string {
  if (!markdown) {
    return ''
  }
  return sanitizeHtml(markdownToHtml(markdown))
}

export interface MarkdownSegment {
  type: 'markdown' | 'code'
  content: string
  language?: string
}

/** Split Markdown into prose and fenced-code segments for copyable code blocks. */
export function splitMarkdownSegments(markdown: string): MarkdownSegment[] {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')
  const segments: MarkdownSegment[] = []
  let buffer: string[] = []
  let codeLines: string[] = []
  let language = ''
  let inCode = false

  const flushMarkdown = (): void => {
    if (buffer.length > 0) {
      const text = buffer.join('\n')
      if (text.trim()) {
        segments.push({ type: 'markdown', content: text })
      }
      buffer = []
    }
  }

  for (const line of lines) {
    if (inCode) {
      if (/^\s*```/.test(line)) {
        segments.push({ type: 'code', language, content: codeLines.join('\n') })
        codeLines = []
        language = ''
        inCode = false
      } else {
        codeLines.push(line)
      }
      continue
    }
    if (/^\s*```/.test(line)) {
      flushMarkdown()
      inCode = true
      language = line.trim().replace(/^```/, '').trim()
      codeLines = []
      continue
    }
    buffer.push(line)
  }
  if (inCode) {
    segments.push({ type: 'code', language, content: codeLines.join('\n') })
  }
  flushMarkdown()
  return segments
}

/** Strip Markdown syntax for compact plain-text previews. */
export function stripMarkdown(markdown: string | null | undefined): string {
  if (!markdown) {
    return ''
  }
  return markdown
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_~-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}
