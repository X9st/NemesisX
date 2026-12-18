import type { ProblemDetails } from '@/api/types'
import { handleSessionExpired } from '@/lib/sessionExpiry'
import { useAuthStore } from '@/stores/authStore'

export const API_BASE = '/api/v1'
const DEFAULT_TIMEOUT_MS = 30_000

export class ApiError extends Error {
  readonly status: number

  readonly detail: string

  readonly code: string | null

  readonly requestId: string | null

  readonly title: string | null

  constructor(init: {
    status: number
    detail: string
    code?: string | null
    requestId?: string | null
    title?: string | null
  }) {
    super(init.detail)
    this.name = 'ApiError'
    this.status = init.status
    this.detail = init.detail
    this.code = init.code ?? null
    this.requestId = init.requestId ?? null
    this.title = init.title ?? null
  }
}

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

export interface ApiFetchOptions {
  method?: HttpMethod
  body?: unknown
  /** Raw request body (binary uploads); bypasses JSON serialization. */
  rawBody?: BodyInit
  query?: Record<string, string | number | boolean | null | undefined>
  headers?: Record<string, string>
  signal?: AbortSignal
  timeoutMs?: number
  auth?: boolean
}

function buildUrl(path: string, query?: ApiFetchOptions['query']): string {
  const base = path.startsWith('/api') || path.startsWith('/healthz') ? path : `${API_BASE}${path}`
  if (!query) {
    return base
  }
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') {
      params.set(key, String(value))
    }
  }
  const qs = params.toString()
  return qs ? `${base}${base.includes('?') ? '&' : '?'}${qs}` : base
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function problemToError(problem: Partial<ProblemDetails>, status: number): ApiError {
  const rawDetail: unknown = problem.detail
  let detail = typeof rawDetail === 'string' ? rawDetail : ''
  if (!detail && Array.isArray(rawDetail)) {
    detail = rawDetail
      .map((item) =>
        isRecord(item) && typeof item.msg === 'string' ? item.msg : JSON.stringify(item),
      )
      .join('；')
  }
  if (!detail) {
    detail = typeof problem.title === 'string' && problem.title ? problem.title : `请求失败（HTTP ${status}）`
  }
  return new ApiError({
    status,
    detail,
    code: typeof problem.code === 'string' ? problem.code : null,
    requestId: typeof problem.request_id === 'string' ? problem.request_id : null,
    title: typeof problem.title === 'string' ? problem.title : null,
  })
}

async function toApiError(response: Response): Promise<ApiError> {
  let problem: Partial<ProblemDetails> = {}
  try {
    const text = await response.text()
    if (text) {
      const parsed: unknown = JSON.parse(text)
      if (isRecord(parsed)) {
        problem = parsed
      }
    }
  } catch {
    problem = {}
  }
  return problemToError(problem, response.status)
}

/** Low-level request helper: returns the raw `Response`, throws `ApiError` on failure. */
export async function apiFetchRaw(path: string, options: ApiFetchOptions = {}): Promise<Response> {
  const {
    method = 'GET',
    body,
    rawBody,
    query,
    headers,
    signal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    auth = true,
  } = options
  const url = buildUrl(path, query)
  const finalHeaders: Record<string, string> = { Accept: 'application/json', ...headers }
  if (auth) {
    const token = useAuthStore.getState().token
    if (token) {
      finalHeaders.Authorization = `Bearer ${token}`
    }
  }
  let payload: BodyInit | undefined = rawBody
  if (body !== undefined && rawBody === undefined) {
    payload = JSON.stringify(body)
    finalHeaders['Content-Type'] = 'application/json'
  }

  const controller = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)
  const onAbort = (): void => controller.abort()
  if (signal) {
    if (signal.aborted) {
      controller.abort()
    } else {
      signal.addEventListener('abort', onAbort, { once: true })
    }
  }

  let response: Response
  try {
    response = await fetch(url, {
      method,
      headers: finalHeaders,
      body: payload,
      signal: controller.signal,
    })
  } catch (error) {
    if (signal?.aborted) {
      throw error
    }
    if (timedOut) {
      throw new ApiError({
        status: 0,
        detail: `请求超时（${Math.round(timeoutMs / 1000)} 秒），控制面未响应`,
      })
    }
    throw new ApiError({ status: 0, detail: '网络错误：无法连接控制面' })
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
  }

  if (response.status === 401 && auth) {
    handleSessionExpired()
  }
  if (!response.ok) {
    throw await toApiError(response)
  }
  return response
}

/**
 * Standard JSON request: unwraps the `{ data, meta }` envelope and returns `data`.
 */
export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const response = await apiFetchRaw(path, options)
  if (response.status === 204) {
    return undefined as T
  }
  const text = await response.text()
  if (!text) {
    return undefined as T
  }
  let payload: unknown
  try {
    payload = JSON.parse(text)
  } catch {
    throw new ApiError({ status: response.status, detail: '控制面返回了无法解析的响应体' })
  }
  if (isRecord(payload) && 'data' in payload && 'meta' in payload) {
    return payload.data as T
  }
  return payload as T
}
