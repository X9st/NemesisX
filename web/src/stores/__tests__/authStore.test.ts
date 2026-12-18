import { beforeEach, describe, expect, it } from 'vitest'

import type { UserOut, WorkspaceOut } from '@/api/types'
import { AUTH_STORAGE_KEY, useAuthStore } from '@/stores/authStore'
import { makeUser, makeWorkspace } from '@/test/fixtures'

interface PersistedAuth {
  state: {
    token: string | null
    user: UserOut | null
    currentWorkspaceId: string | null
    workspaces: WorkspaceOut[]
  }
}

function readPersisted(): PersistedAuth['state'] {
  const raw = localStorage.getItem(AUTH_STORAGE_KEY)
  expect(raw).toBeTruthy()
  const parsed = JSON.parse(raw ?? '{}') as PersistedAuth
  return parsed.state
}

beforeEach(() => {
  localStorage.clear()
  useAuthStore.setState({
    token: null,
    user: null,
    currentWorkspaceId: null,
    workspaces: [],
  })
})

describe('authStore', () => {
  it('setSession 写入 token 与 user 并持久化到 localStorage', () => {
    const user = makeUser()
    useAuthStore.getState().setSession({ token: 'jwt-token', user })
    const state = useAuthStore.getState()
    expect(state.token).toBe('jwt-token')
    expect(state.user?.email).toBe(user.email)

    const persisted = readPersisted()
    expect(persisted.token).toBe('jwt-token')
    expect(persisted.user?.id).toBe(user.id)
  })

  it('setWorkspaces 自动选中第一个工作空间，并保留仍然有效的当前选择', () => {
    const ws1 = makeWorkspace({ id: 'ws-1', slug: 'alpha' })
    const ws2 = makeWorkspace({ id: 'ws-2', slug: 'beta' })
    useAuthStore.getState().setWorkspaces([ws1, ws2])
    expect(useAuthStore.getState().currentWorkspaceId).toBe('ws-1')

    useAuthStore.getState().setWorkspace('ws-2')
    expect(useAuthStore.getState().currentWorkspaceId).toBe('ws-2')

    useAuthStore.getState().setWorkspaces([ws2])
    expect(useAuthStore.getState().currentWorkspaceId).toBe('ws-2')

    useAuthStore.getState().setWorkspaces([ws1])
    expect(useAuthStore.getState().currentWorkspaceId).toBe('ws-1')
  })

  it('setWorkspace 切换并持久化当前工作空间', () => {
    useAuthStore.getState().setWorkspaces([makeWorkspace({ id: 'ws-1' }), makeWorkspace({ id: 'ws-2' })])
    useAuthStore.getState().setWorkspace('ws-2')
    expect(readPersisted().currentWorkspaceId).toBe('ws-2')
  })

  it('logout 清空会话、用户与工作空间并同步持久化', () => {
    useAuthStore.getState().setSession({ token: 'jwt-token', user: makeUser() })
    useAuthStore.getState().setWorkspaces([makeWorkspace()])
    useAuthStore.getState().logout()

    const state = useAuthStore.getState()
    expect(state.token).toBeNull()
    expect(state.user).toBeNull()
    expect(state.workspaces).toEqual([])
    expect(state.currentWorkspaceId).toBeNull()

    const persisted = readPersisted()
    expect(persisted.token).toBeNull()
    expect(persisted.user).toBeNull()
    expect(persisted.workspaces).toEqual([])
  })
})
