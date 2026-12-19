import { beforeEach, describe, expect, it } from 'vitest'

import { LAYOUT_STORAGE_KEY, useLayoutStore } from '@/stores/layoutStore'

beforeEach(() => {
  localStorage.removeItem(LAYOUT_STORAGE_KEY)
  useLayoutStore.setState({
    theme: 'dark',
    sidebarCollapsed: false,
    outlineCollapsed: false,
    workbenchViewMode: 'conversation',
  })
})

describe('layoutStore 侧边栏折叠状态', () => {
  it('默认展开并支持切换与显式设置', () => {
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(false)

    useLayoutStore.getState().toggleSidebar()
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true)

    useLayoutStore.getState().setSidebarCollapsed(false)
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(false)

    useLayoutStore.getState().setSidebarCollapsed(true)
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true)
  })

  it('折叠状态持久化到 localStorage', () => {
    useLayoutStore.getState().setSidebarCollapsed(true)

    const raw = localStorage.getItem(LAYOUT_STORAGE_KEY)
    expect(raw).not.toBeNull()
    const persisted = JSON.parse(raw ?? '{}') as { state?: { sidebarCollapsed?: boolean } }
    expect(persisted.state?.sidebarCollapsed).toBe(true)
  })

  it('主题切换独立于侧边栏状态', () => {
    useLayoutStore.getState().setSidebarCollapsed(true)
    useLayoutStore.getState().toggleTheme()

    expect(useLayoutStore.getState().theme).toBe('light')
    expect(useLayoutStore.getState().sidebarCollapsed).toBe(true)
  })
})

describe('layoutStore 工作台偏好', () => {
  it('执行大纲折叠状态与主视区视图模式持久化', () => {
    expect(useLayoutStore.getState().outlineCollapsed).toBe(false)
    expect(useLayoutStore.getState().workbenchViewMode).toBe('conversation')

    useLayoutStore.getState().setOutlineCollapsed(true)
    useLayoutStore.getState().setWorkbenchViewMode('graph')

    const raw = localStorage.getItem(LAYOUT_STORAGE_KEY)
    expect(raw).not.toBeNull()
    const persisted = JSON.parse(raw ?? '{}') as {
      state?: { outlineCollapsed?: boolean; workbenchViewMode?: string }
    }
    expect(persisted.state?.outlineCollapsed).toBe(true)
    expect(persisted.state?.workbenchViewMode).toBe('graph')

    useLayoutStore.getState().toggleOutline()
    expect(useLayoutStore.getState().outlineCollapsed).toBe(false)
  })
})
