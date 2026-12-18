import { apiFetch } from '@/api/http'
import type { LoginRequest, RegisterRequest, TokenResponse, UserOut } from '@/api/types'

export function login(body: LoginRequest): Promise<TokenResponse> {
  return apiFetch<TokenResponse>('/auth/login', { method: 'POST', body, auth: false })
}

export function register(body: RegisterRequest): Promise<TokenResponse> {
  return apiFetch<TokenResponse>('/auth/register', { method: 'POST', body, auth: false })
}

export function fetchMe(): Promise<UserOut> {
  return apiFetch<UserOut>('/auth/me')
}
