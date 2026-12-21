import { Suspense } from 'react'
import {
  Link,
  Outlet,
  createRootRoute,
  createRoute,
  createRouter,
  lazyRouteComponent,
  redirect,
} from '@tanstack/react-router'

import { AppShell } from '@/components/AppShell'
import { Spinner } from '@/components/ui/Spinner'
import { AssetsPage } from '@/features/assets/AssetsPage'
import { LoginPage } from '@/features/auth/LoginPage'
import { DashboardPage } from '@/features/dashboard/DashboardPage'
import { EngagementsPage } from '@/features/engagements/EngagementsPage'
import { FindingsPage } from '@/features/findings/FindingsPage'
import { FindingDetailPage } from '@/features/findings/FindingDetailPage'
import { RunnersPage } from '@/features/runners/RunnersPage'
import { SettingsPage } from '@/features/settings/SettingsPage'
import { ToolsPage } from '@/features/tools/ToolsPage'
import { useAuthStore } from '@/stores/authStore'

function RootLayout() {
  return <Outlet />
}

function AppLayout() {
  return (
    <AppShell>
      <Suspense
        fallback={
          <div className="flex h-full items-center justify-center">
            <Spinner label="加载页面…" />
          </div>
        }
      >
        <Outlet />
      </Suspense>
    </AppShell>
  )
}

function NotFoundPage() {
  return (
    <div className="w-full px-6 py-16 lg:px-8">
      <p className="font-mono text-xs text-ink-subtle">404</p>
      <h1 className="mt-2 text-xl font-semibold tracking-tight text-ink">页面不存在</h1>
      <p className="mt-2 text-sm text-ink-muted">该路径尚未在工作台中定义。</p>
      <Link to="/" className="mt-4 inline-flex text-xs font-medium text-accent hover:underline">
        返回总览
      </Link>
    </div>
  )
}

const rootRoute = createRootRoute({
  component: RootLayout,
  notFoundComponent: NotFoundPage,
})

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/login',
  validateSearch: (
    search: Record<string, unknown>,
  ): { redirect?: string; expired?: string } => {
    const rawRedirect = search.redirect
    const redirectPath =
      typeof rawRedirect === 'string' &&
      rawRedirect.startsWith('/') &&
      !rawRedirect.startsWith('//')
        ? rawRedirect
        : undefined
    return {
      redirect: redirectPath,
      expired: search.expired === '1' ? '1' : undefined,
    }
  },
  beforeLoad: () => {
    if (useAuthStore.getState().token) {
      throw redirect({ to: '/' })
    }
  },
  component: LoginPage,
})

const appRoute = createRoute({
  getParentRoute: () => rootRoute,
  id: 'app',
  beforeLoad: () => {
    if (!useAuthStore.getState().token) {
      throw redirect({ to: '/login' })
    }
  },
  component: AppLayout,
})

const indexRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/',
  component: DashboardPage,
})

const engagementsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/engagements',
  validateSearch: (search: Record<string, unknown>): { new?: string; restore?: string } => ({
    new: typeof search.new === 'string' ? search.new : undefined,
    restore: typeof search.restore === 'string' ? search.restore : undefined,
  }),
  component: EngagementsPage,
})

const workbenchRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/engagements/$eid',
  // Heavy IDE deps (XYFlow / Allotment / Monaco / virtual list) load on demand.
  component: lazyRouteComponent(
    () => import('@/features/workbench/WorkbenchPage'),
    'WorkbenchPage',
  ),
})

const assetsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/assets',
  component: AssetsPage,
})

const findingsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/findings',
  component: FindingsPage,
})

const findingDetailRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/findings/$findingId',
  component: FindingDetailPage,
})

const playbooksRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/playbooks',
  // Monaco YAML editor is code-split out of the initial bundle.
  component: lazyRouteComponent(
    () => import('@/features/playbooks/PlaybooksPage'),
    'PlaybooksPage',
  ),
})

const runnersRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/runners',
  component: RunnersPage,
})

const skillsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/skills',
  // Offline Monaco Markdown editor is code-split out of the initial bundle.
  component: lazyRouteComponent(
    () => import('@/features/skills/SkillsPage'),
    'SkillsPage',
  ),
})

const toolsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/tools',
  component: ToolsPage,
})

const settingsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: '/settings',
  component: SettingsPage,
})

const routeTree = rootRoute.addChildren([
  loginRoute,
  appRoute.addChildren([
    indexRoute,
    engagementsRoute,
    workbenchRoute,
    assetsRoute,
    findingsRoute,
    findingDetailRoute,
    playbooksRoute,
    runnersRoute,
    skillsRoute,
    toolsRoute,
    settingsRoute,
  ]),
])

export const router = createRouter({
  routeTree,
  defaultPreload: 'intent',
})

declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router
  }
}
