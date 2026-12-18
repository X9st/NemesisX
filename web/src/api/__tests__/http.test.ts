import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, apiFetch } from '@/api/http'
import {
  resetSessionExpiredGuard,
  setSessionExpiredHandler,
} from '@/lib/sessionExpiry'
import { useAuthStore } from '@/stores/authStore'

function problemResponse(status: number, detail: string): Response {
  return new Response(
    JSON.stringify({
      type: 'https://nemesisx.dev/problems/unauthorized',
      title: 'Unauthorized',
      status,
      detail,
      code: 'unauthorized',
    }),
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  )
}

beforeEach(() => {
  resetSessionExpiredGuard()
  useAuthStore.setState({ token: 'expired-token', user: null, workspaces: [] })
})

afterEach(() => {
  setSessionExpiredHandler(null)
  vi.unstubAllGlobals()
  useAuthStore.getState().logout()
})

describe('apiFetch 登录态过期处理', () => {
  it('401 触发全局过期处理并抛出 ApiError', async () => {
    const onExpired = vi.fn()
    setSessionExpiredHandler(onExpired)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(problemResponse(401, 'token has expired')))

    await expect(apiFetch('/workspaces')).rejects.toBeInstanceOf(ApiError)
    expect(onExpired).toHaveBeenCalledTimes(1)
  })

  it('登录接口的 401 不触发登录态过期跳转', async () => {
    const onExpired = vi.fn()
    setSessionExpiredHandler(onExpired)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(problemResponse(401, 'Invalid email or password')))

    await expect(
      apiFetch('/auth/login', {
        method: 'POST',
        body: { email: 'a@b.c', password: 'x' },
        auth: false,
      }),
    ).rejects.toBeInstanceOf(ApiError)
    expect(onExpired).not.toHaveBeenCalled()
  })
})
