import { create } from 'zustand'
import { persist } from 'zustand/middleware'

import type { UserOut, WorkspaceOut } from '@/api/types'

export const AUTH_STORAGE_KEY = 'nemesisx.auth'

export interface AuthState {
  token: string | null
  user: UserOut | null
  currentWorkspaceId: string | null
  workspaces: WorkspaceOut[]
  setSession: (session: { token: string; user: UserOut }) => void
  setUser: (user: UserOut) => void
  setWorkspaces: (workspaces: WorkspaceOut[]) => void
  setWorkspace: (workspaceId: string) => void
  logout: () => void
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      user: null,
      currentWorkspaceId: null,
      workspaces: [],
      setSession: ({ token, user }) => set({ token, user }),
      setUser: (user) => set({ user }),
      setWorkspaces: (workspaces) =>
        set((state) => {
          const stillValid =
            state.currentWorkspaceId !== null &&
            workspaces.some((workspace) => workspace.id === state.currentWorkspaceId)
          return {
            workspaces,
            currentWorkspaceId: stillValid
              ? state.currentWorkspaceId
              : (workspaces[0]?.id ?? null),
          }
        }),
      setWorkspace: (workspaceId) => set({ currentWorkspaceId: workspaceId }),
      logout: () =>
        set({ token: null, user: null, currentWorkspaceId: null, workspaces: [] }),
    }),
    {
      name: AUTH_STORAGE_KEY,
      version: 1,
      partialize: (state) => ({
        token: state.token,
        user: state.user,
        currentWorkspaceId: state.currentWorkspaceId,
        workspaces: state.workspaces,
      }),
    },
  ),
)
