import { useEffect, useState } from 'react'
import { MonacoEditor } from '@/components/MonacoEditor'
import { Send } from 'lucide-react'

import { replayRequest } from '@/api/engagements'
import type { CheckpointOut, ReplayRequest, ReplayResult } from '@/api/types'
import { Badge, type Tone } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { Notice } from '@/components/ui/Notice'
import { ShortId } from '@/components/ui/ShortId'
import { errorMessage } from '@/lib/errors'
import { formatDuration } from '@/lib/format'
import { blockReasonLabel } from '@/lib/labels'
import { useLayoutStore } from '@/stores/layoutStore'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function buildInitialRequest(checkpoint: CheckpointOut | null): string {
  const payload = checkpoint?.payload ?? {}
  const args = isRecord(payload.arguments) ? payload.arguments : {}
  const method = typeof args.method === 'string' ? args.method : 'GET'
  const url = typeof args.url === 'string' ? args.url : ''
  const headers = isRecord(args.headers) ? args.headers : {}
  const body = typeof args.body === 'string' ? args.body : ''
  return JSON.stringify({ method, url, headers, body, timeout_seconds: 15 }, null, 2)
}

function statusTone(statusCode: number): Tone {
  if (statusCode >= 500) {
    return 'danger'
  }
  if (statusCode >= 400) {
    return 'warn'
  }
  if (statusCode >= 200 && statusCode < 300) {
    return 'ok'
  }
  return 'neutral'
}

interface TrafficReplayTabProps {
  engagementId: string
  checkpoint: CheckpointOut | null
  canReplay: boolean
}

export function TrafficReplayTab({ engagementId, checkpoint, canReplay }: TrafficReplayTabProps) {
  const theme = useLayoutStore((state) => state.theme)
  const [requestText, setRequestText] = useState(() => buildInitialRequest(checkpoint))
  const [result, setResult] = useState<ReplayResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    setRequestText(buildInitialRequest(checkpoint))
    setResult(null)
    setError(null)
  }, [checkpoint?.id])

  const onSend = async (): Promise<void> => {
    setError(null)
    if (!canReplay) {
      setError('需要任务执行权限才能重放请求')
      return
    }
    let parsed: unknown
    try {
      parsed = JSON.parse(requestText)
    } catch {
      setError('请求 JSON 解析失败，请检查语法（引号、逗号、括号）')
      return
    }
    if (!isRecord(parsed) || typeof parsed.method !== 'string' || typeof parsed.url !== 'string') {
      setError('请求 JSON 必须包含字符串字段 method 与 url')
      return
    }
    const url = parsed.url.trim()
    if (!url) {
      setError('url 不能为空')
      return
    }
    const body: ReplayRequest = { method: parsed.method.trim().toUpperCase() || 'GET', url }
    if (isRecord(parsed.headers)) {
      const headers: Record<string, string> = {}
      for (const [key, value] of Object.entries(parsed.headers)) {
        if (typeof value === 'string') {
          headers[key] = value
        }
      }
      body.headers = headers
    }
    if (typeof parsed.body === 'string' && parsed.body) {
      body.body = parsed.body
    }
    if (typeof parsed.timeout_seconds === 'number' && Number.isFinite(parsed.timeout_seconds)) {
      body.timeout_seconds = parsed.timeout_seconds
    }
    if (checkpoint) {
      body.checkpoint_node_id = checkpoint.id
    }
    setPending(true)
    try {
      const response = await replayRequest(engagementId, body)
      setResult(response)
    } catch (err) {
      setError(errorMessage(err, '请求重放失败'))
    } finally {
      setPending(false)
    }
  }

  const editorTheme = theme === 'dark' ? 'vs-dark' : 'light'

  return (
    <div className="flex flex-col gap-3 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-[13px] font-semibold tracking-wide text-ink-subtle uppercase">
            请求重放（经由安全护栏）
          </h3>
          <p className="mt-0.5 flex items-center gap-1 font-mono text-[12px] text-ink-subtle">
            {checkpoint ? (
              <>
                <span>上下文检查点</span>
                <ShortId id={checkpoint.id} label="节点 ID" />
              </>
            ) : (
              <span>未选择检查点（可自由构造请求）</span>
            )}
          </p>
        </div>
        <Button
          variant="primary"
          size="sm"
          loading={pending}
          disabled={!canReplay}
          title={canReplay ? undefined : '需要任务执行权限'}
          icon={<Send className="size-3" aria-hidden="true" />}
          onClick={() => void onSend()}
        >
          发送 / 重放
        </Button>
      </div>

      <div className="overflow-hidden rounded-md border border-line">
        <MonacoEditor
          height="200px"
          language="json"
          theme={editorTheme}
          value={requestText}
          onChange={(value) => setRequestText(value ?? '')}
          options={{
            minimap: { enabled: false },
            fontSize: 14,
            lineNumbers: 'on',
            scrollBeyondLastLine: false,
            wordWrap: 'on',
            automaticLayout: true,
            tabSize: 2,
            padding: { top: 8, bottom: 8 },
          }}
        />
      </div>

      {error ? <Notice tone="danger">{error}</Notice> : null}

      {result ? (
        <div className="flex flex-col gap-2 rounded-md border border-line bg-canvas p-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={statusTone(result.status_code)} mono>
              HTTP {result.status_code}
            </Badge>
            <span className="font-mono text-[13px] text-ink-muted">
              {result.method} {result.url}
            </span>
            <span className="font-mono text-[13px] text-ink-subtle">
              {formatDuration(result.duration_ms ?? 0)}
            </span>
            {result.blocked ? (
              <Badge tone="danger" title={result.block_reason}>
                已被安全护栏拦截{result.block_reason ? ` · ${blockReasonLabel(result.block_reason)}` : ''}
              </Badge>
            ) : (
              <Badge tone="ok">已放行</Badge>
            )}
          </div>
          {result.evidence_sha256 ? (
            <p className="font-mono text-[12px] break-all text-ink-subtle">
              证据校验值（SHA-256）：{result.evidence_sha256}
            </p>
          ) : null}
          <div>
            <p className="mb-1 text-[13px] text-ink-subtle">响应头</p>
            <JsonBlock value={result.headers} maxHeightClass="max-h-32" copyable />
          </div>
          <div>
            <p className="mb-1 text-[13px] text-ink-subtle">响应体</p>
            <pre className="max-h-56 overflow-auto rounded-md border border-line bg-panel p-2.5 font-mono text-[13px] leading-relaxed break-all whitespace-pre-wrap text-ink-muted">
              {result.body || '（空响应体）'}
            </pre>
          </div>
        </div>
      ) : null}
    </div>
  )
}
