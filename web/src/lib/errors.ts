import { ApiError } from '@/api/http'

/** Turn any thrown value into a human-readable, Chinese error message. */
export function errorMessage(error: unknown, fallback = '操作失败，请稍后重试'): string {
  if (error instanceof ApiError) {
    if (error.status === 0) {
      return error.detail || '无法连接控制面，请检查服务是否已启动'
    }
    return error.detail || error.title || `请求失败（HTTP ${error.status}）`
  }
  if (error instanceof Error && error.message) {
    return error.message
  }
  return fallback
}

export function isForbidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}
