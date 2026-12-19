import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MessageSquare, Send } from 'lucide-react'

import { createSideQuestion, listSideQuestions } from '@/api/engagements'
import type { SideQuestionOut } from '@/api/types'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { Textarea } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { ShortId } from '@/components/ui/ShortId'
import { SanitizedMarkdown } from '@/components/ui/SanitizedMarkdown'
import { Spinner } from '@/components/ui/Spinner'
import { errorMessage } from '@/lib/errors'
import { formatRelativeTime } from '@/lib/format'

interface SideQuestionsPanelProps {
  engagementId: string
  checkpointId: string | null
}

function SideQuestionItem({ item }: { item: SideQuestionOut }) {
  return (
    <li className="rounded-md border border-line bg-canvas p-2.5">
      <div className="flex items-start justify-between gap-2">
        <p className="min-w-0 flex-1 text-xs leading-relaxed break-words text-ink">
          {item.question_md}
        </p>
        <span className="shrink-0 font-mono text-[12px] text-ink-subtle">
          {formatRelativeTime(item.created_at)}
        </span>
      </div>
      {item.checkpoint_node_id ? (
        <p className="mt-1 flex items-center gap-1 font-mono text-[12px] text-ink-subtle">
          上下文检查点 <ShortId id={item.checkpoint_node_id} label="节点 ID" />
        </p>
      ) : null}
      <div className="mt-2 border-t border-line pt-2">
        {item.answer_md ? (
          <SanitizedMarkdown markdown={item.answer_md} emptyText="—" />
        ) : (
          <Badge tone="warn">待回答</Badge>
        )}
      </div>
    </li>
  )
}

export function SideQuestionsPanel({ engagementId, checkpointId }: SideQuestionsPanelProps) {
  const queryClient = useQueryClient()
  const [question, setQuestion] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const questionsQuery = useQuery({
    queryKey: ['side-questions', engagementId],
    queryFn: () => listSideQuestions(engagementId),
    enabled: Boolean(engagementId),
  })

  const submitQuestion = async (): Promise<void> => {
    const text = question.trim()
    if (!text) {
      setError('请输入要提问的内容')
      return
    }
    setPending(true)
    setError(null)
    try {
      await createSideQuestion(engagementId, {
        question: text,
        checkpoint_node_id: checkpointId,
      })
      setQuestion('')
      await queryClient.invalidateQueries({ queryKey: ['side-questions', engagementId] })
    } catch (err) {
      setError(errorMessage(err, 'AI 助手提问失败'))
    } finally {
      setPending(false)
    }
  }

  const items = questionsQuery.data ?? []

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2">
        {questionsQuery.isPending ? (
          <div className="flex h-full items-center justify-center">
            <Spinner label="加载提问记录…" />
          </div>
        ) : questionsQuery.isError ? (
          <Notice tone="danger">提问记录加载失败：{errorMessage(questionsQuery.error)}</Notice>
        ) : items.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-4 text-center">
            <MessageSquare className="size-4 text-ink-subtle" aria-hidden="true" />
            <p className="text-xs text-ink-muted">还没有向 AI 助手提问</p>
            <p className="max-w-sm text-[13px] leading-relaxed text-ink-subtle">
              向 AI 助手提问不会干扰当前任务执行；若已选中画布节点，问题会自动附带该节点的上下文。
            </p>
          </div>
        ) : (
          <ul className="flex flex-col gap-2">
            {items.map((item) => (
              <SideQuestionItem key={item.id} item={item} />
            ))}
          </ul>
        )}
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault()
          void submitQuestion()
        }}
        className="shrink-0 border-t border-line p-2.5"
      >
        {error ? (
          <div className="mb-2">
            <Notice tone="danger">{error}</Notice>
          </div>
        ) : null}
        <div className="flex items-end gap-2">
          <Textarea
            aria-label="向 AI 助手提问"
            rows={2}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="例如：这个接口是否校验了租户 ID？（Enter 提交，Shift+Enter 换行）"
            className="flex-1"
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                void submitQuestion()
              }
            }}
          />
          <Button
            type="submit"
            variant="primary"
            loading={pending}
            icon={<Send className="size-3" aria-hidden="true" />}
          >
            发送提问
          </Button>
        </div>
        {checkpointId ? (
          <p className="mt-1.5 flex items-center gap-1 font-mono text-[12px] text-ink-subtle">
            附带检查点上下文：<ShortId id={checkpointId} label="节点 ID" />
          </p>
        ) : null}
      </form>
    </div>
  )
}
