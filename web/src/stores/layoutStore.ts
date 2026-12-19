import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export type ThemeMode = 'dark' | 'light'
export type WorkbenchViewMode = 'conversation' | 'graph'

interface LayoutState {
  theme: ThemeMode
  sidebarCollapsed: boolean
  outlineCollapsed: boolean
  workbenchViewMode: WorkbenchViewMode
  setTheme: (theme: ThemeMode) => void
  toggleTheme: () => void
  toggleSidebar: () => void
  setSidebarCollapsed: (collapsed: boolean) => void
  toggleOutline: () => void
  setOutlineCollapsed: (collapsed: boolean) => void
  setWorkbenchViewMode: (mode: WorkbenchViewMode) => void
}

export const LAYOUT_STORAGE_KEY = 'nemesisx.layout'

export const useLayoutStore = create<LayoutState>()(
  persist(
    (set) => ({
      theme: 'dark',
      sidebarCollapsed: false,
      outlineCollapsed: false,
      workbenchViewMode: 'conversation',
      setTheme: (theme) => set({ theme }),
      toggleTheme: () => set((state) => ({ theme: state.theme === 'dark' ? 'light' : 'dark' })),
      toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
      setSidebarCollapsed: (sidebarCollapsed) => set({ sidebarCollapsed }),
      toggleOutline: () => set((state) => ({ outlineCollapsed: !state.outlineCollapsed })),
      setOutlineCollapsed: (outlineCollapsed) => set({ outlineCollapsed }),
      setWorkbenchViewMode: (workbenchViewMode) => set({ workbenchViewMode }),
    }),
    {
      name: LAYOUT_STORAGE_KEY,
      version: 1,
      partialize: (state) => ({
        theme: state.theme,
        sidebarCollapsed: state.sidebarCollapsed,
        outlineCollapsed: state.outlineCollapsed,
        workbenchViewMode: state.workbenchViewMode,
      }),
    },
  ),
)
