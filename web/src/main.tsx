import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from '@tanstack/react-router'

import { setSessionExpiredHandler } from '@/lib/sessionExpiry'
import { router } from '@/routes/router'
import { useAuthStore } from '@/stores/authStore'
import { useEventStore } from '@/stores/eventStore'
import { toast } from '@/stores/toastStore'

import './styles/index.css'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30_000,
      refetchOnWindowFocus: false,
    },
  },
})

setSessionExpiredHandler(() => {
  const onLogin = window.location.pathname.startsWith('/login')
  const current = window.location.pathname + window.location.search
  useAuthStore.getState().logout()
  useEventStore.getState().reset(null)
  queryClient.clear()
  if (onLogin) {
    return
  }
  toast.error('登录已过期，请重新登录')
  const redirect =
    current.startsWith('/') && !current.startsWith('//') ? current : undefined
  void router.navigate({ to: '/login', search: { redirect, expired: '1' }, replace: true })
})

const container = document.getElementById('root')
if (!container) {
  throw new Error('Root element #root not found')
}

createRoot(container).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
