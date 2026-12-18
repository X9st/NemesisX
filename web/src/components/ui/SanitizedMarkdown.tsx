import { renderMarkdown } from '@/lib/markdown'
import { cn } from '@/components/ui/cn'

interface SanitizedMarkdownProps {
  markdown: string | null | undefined
  className?: string
  emptyText?: string
}

/**
 * Renders Markdown through the hand-written renderer + DOMPurify.
 * The HTML string is always sanitized before reaching `dangerouslySetInnerHTML`.
 */
export function SanitizedMarkdown({
  markdown,
  className,
  emptyText = '暂无内容',
}: SanitizedMarkdownProps) {
  const html = renderMarkdown(markdown)
  if (!html) {
    return <p className="text-xs text-ink-subtle">{emptyText}</p>
  }
  return (
    <div
      className={cn('md-body text-xs leading-relaxed text-ink-muted', className)}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}
