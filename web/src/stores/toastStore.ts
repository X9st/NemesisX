import { create } from 'zustand'

export type ToastKind = 'info' | 'success' | 'error'

export interface ToastItem {
  id: string
  kind: ToastKind
  text: string
}

interface ToastState {
  toasts: ToastItem[]
  push: (kind: ToastKind, text: string) => string
  dismiss: (id: string) => void
}

let counter = 0

export const useToastStore = create<ToastState>((set) => ({
  toasts: [],
  push: (kind, text) => {
    counter += 1
    const id = `toast-${Date.now()}-${counter}`
    set((state) => ({ toasts: [...state.toasts, { id, kind, text }].slice(-4) }))
    setTimeout(() => {
      useToastStore.getState().dismiss(id)
    }, 5_000)
    return id
  },
  dismiss: (id) => set((state) => ({ toasts: state.toasts.filter((item) => item.id !== id) })),
}))

export const toast = {
  info: (text: string): string => useToastStore.getState().push('info', text),
  success: (text: string): string => useToastStore.getState().push('success', text),
  error: (text: string): string => useToastStore.getState().push('error', text),
}
