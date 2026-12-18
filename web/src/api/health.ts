export interface HealthResponse {
  status: string
  service: string
}

const HEALTH_TIMEOUT_MS = 5_000

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== 'object' || value === null) {
    return false
  }
  const record = value as Record<string, unknown>
  return typeof record.status === 'string' && typeof record.service === 'string'
}

/**
 * Milestone 0：Workbench 健康检查。
 * 由 Vite 的 healthzPlugin 在 dev/preview 下直接响应；
 * Milestone 4 起 web/src/api/ 将切换为 OpenAPI 3.1 自动生成的强类型客户端。
 */
export async function fetchWorkbenchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const timeout = AbortSignal.timeout(HEALTH_TIMEOUT_MS)
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout
  const response = await fetch('/healthz', {
    method: 'GET',
    signal: combined,
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    throw new Error(`Workbench health check failed: HTTP ${response.status}`)
  }
  const payload: unknown = await response.json()
  if (!isHealthResponse(payload)) {
    throw new Error('Workbench health check returned an unexpected payload')
  }
  return payload
}
