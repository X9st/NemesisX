import { useEffect, useState } from 'react'
import { MonacoEditor } from '@/components/MonacoEditor'
import { Send } from 'lucide-react'

import { replayRequest } from '@/api/engagements'
import type {
  CheckpointOut,
  FindingEvidenceRequest,
  ReplayRequest,
  ReplayResult,
} from '@/api/types'
import { Badge, type Tone } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { JsonBlock } from '@/components/ui/JsonBlock'
import { Notice } from '@/components/ui/Notice'
import { ShortId } from '@/components/ui/ShortId'
import { errorMessage } from '@/lib/errors'
import { formatDuration } from '@/lib/format'
import { blockReasonLabel } from '@/lib/labels'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function stringHeaders(value: unknown): Record<string, string> {
  if (!isRecord(value)) {
    return {}
  }
  const headers: Record<string, string> = {}
  for (const [key, item] of Object.entries(value)) {
    if (typeof item === 'string') {
      headers[key] = item
    }
  }
  return headers
}

function buildInitialRequest(
  evidenceRequest: FindingEvidenceRequest | null | undefined,
  checkpoint: CheckpointOut | null,
): string | null {
  const evidenceUrl = evidenceRequest?.url?.trim() ?? ''
  if (evidenceUrl) {
    return JSON.stringify(
      {
        method: (evidenceRequest?.method ?? 'GET').toUpperCase() || 'GET',
        url: evidenceUrl,
        headers: evidenceRequest?.headers ?? {},
        body: evidenceRequest?.body ?? '',
        timeout_seconds: 15,
      },
      null,
      2,
    )
  }
  const payload = checkpoint?.payload ?? {}
  const args = isRecord(payload.arguments) ? payload.arguments : {}
  const url = typeof args.url === 'string' ? args.url.trim() : ''
  if (!url) {
    return null
  }
  const method = typeof args.method === 'string' ? args.method.toUpperCase() : 'GET'
  return JSON.stringify(
    {
      method,
      url,
      headers: stringHeaders(args.headers),
      body: typeof args.body === 'string' ? args.body : '',
      timeout_seconds: 15,
    },
    null,
    2,
  )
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
  evidenceRequest?: FindingEvidenceRequest | null
  canReplay: boolean
}

export function TrafficReplayTab({
  engagementId,
  checkpoint,
  evidenceRequest = null,
  canReplay,
}: TrafficReplayTabProps) {
  const [requestText, setRequestText] = useState<string | null>(() =>
    buildInitialRequest(evidenceRequest, checkpoint),
  )
  const [result, setResult] = useState<ReplayResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    setRequestText(buildInitialRequest(evidenceRequest, checkpoint))
    setResult(null)
    setError(null)
  }, [checkpoint?.id, evidenceRequest])

  const onSend = async (): Promise<void> => {
    setError(null)
    if (!canReplay) {
      setError('需要任务执行权限才能重放请求')
      return
    }
    if (requestText === null) {
      setError('当前未记录可重放的 HTTP 请求')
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

  return (
    <div className="flex flex-col gap-3 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-[13px] font-semibold tracking-wide text-slate-900">
            请求重放（经由安全护栏）
          </h3>
          <p className="mt-0.5 flex items-center gap-1 text-[12px] text-slate-600">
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
          variant="dark"
          size="sm"
          loading={pending}
          disabled={!canReplay || requestText === null}
          title={canReplay ? undefined : '需要任务执行权限'}
          icon={<Send className="size-3" aria-hidden="true" />}
          onClick={() => void onSend()}
        >
          发送 / 重放
        </Button>
      </div>

      {requestText === null ? (
        <Notice tone="info">
          当前未记录可重放的 HTTP 请求。请在对话流中打开触发该漏洞的工具调用节点，或从已确认漏洞进入重放。
        </Notice>
      ) : (
        <div
          className="overflow-hidden rounded-md border border-line"
          data-testid="traffic-request-editor"
        >
          <MonacoEditor
            height="200px"
            language="json"
            theme="light"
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
      )}

      {error ? <Notice tone="danger">{error}</Notice> : null}

      {result ? (
        <div className="flex flex-col gap-2 rounded-md border border-line bg-canvas p-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={statusTone(result.status_code)} mono>
              HTTP {result.status_code}
            </Badge>
            <span className="text-[13px] font-medium text-slate-800">
              {result.method} {result.url}
            </span>
            <span className="text-[13px] text-slate-600">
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
            <p className="text-[12px] break-all text-slate-600">
              证据校验值（SHA-256）：{result.evidence_sha256}
            </p>
          ) : null}
          <div>
            <p className="mb-1 text-[13px] text-slate-700">响应头</p>
            <JsonBlock value={result.headers} maxHeightClass="max-h-32" copyable />
          </div>
          <div>
            <p className="mb-1 text-[13px] text-slate-700">响应体</p>
            <pre className="max-h-56 overflow-auto rounded-md border border-line bg-panel p-2.5 font-mono text-[13px] leading-relaxed break-all whitespace-pre-wrap text-slate-800">
              {result.body || '（空响应体）'}
            </pre>
          </div>
        </div>
      ) : null}
    </div>
  )
}
