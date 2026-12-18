/** Global handler invoked when an authenticated request returns 401. */

type SessionExpiredHandler = () => void

let handler: SessionExpiredHandler | null = null
let lastTriggeredAt = 0

export function setSessionExpiredHandler(next: SessionExpiredHandler | null): void {
  handler = next
}

export function resetSessionExpiredGuard(): void {
  lastTriggeredAt = 0
}

export function handleSessionExpired(): void {
  const now = Date.now()
  if (now - lastTriggeredAt < 3000) {
    return
  }
  lastTriggeredAt = now
  if (handler) {
    handler()
    return
  }
  if (typeof window !== 'undefined') {
    const current = window.location.pathname + window.location.search
    const redirect = current.startsWith('/login')
      ? ''
      : `&redirect=${encodeURIComponent(current)}`
    window.location.replace(`/login?expired=1${redirect}`)
  }
}
