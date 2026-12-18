import {
  createRootRoute,
  createRoute,
  createRouter,
  Link,
  Outlet,
} from '@tanstack/react-router'

import { AppShell } from '@/components/AppShell'
import { DashboardPage } from '@/features/dashboard/DashboardPage'
import { PlaceholderPage } from '@/features/placeholder/PlaceholderPage'

function RootLayout() {
  return (
    <AppShell>
      <Outlet />
    </AppShell>
  )
}

function NotFoundPage() {
  return (
    <div className="mx-auto w-full max-w-5xl px-6 py-16 md:px-10">
      <p className="font-mono text-xs text-ink-subtle">404</p>
      <h1 className="mt-2 text-xl font-semibold tracking-tight text-ink">页面不存在</h1>
      <p className="mt-2 text-sm text-ink-muted">该路径尚未在工作台中定义。</p>
      <Link
        to="/"
        className="mt-4 inline-flex text-xs font-medium text-accent hover:underline"
      >
        返回总览
      </Link>
    </div>
  )
}

const rootRoute = createRootRoute({
  component: RootLayout,
  notFoundComponent: NotFoundPage,
})

const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/',
  component: DashboardPage,
})

const engagementsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/engagements',
  component: () => (
    <PlaceholderPage
      title="评估战役"
      milestone="Milestone 4"
      description="创建并管理评估战役，进入安全 IDE 工作台：Allotment 三栏分屏、XYFlow 攻击路径画布与实时流量瀑布流。"
    />
  ),
})

const assetsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/assets',
  component: () => (
    <PlaceholderPage
      title="全局资产库"
      milestone="Milestone 4"
      description="基于资产 DSL 的高密度检索表、资产风险画像与外部资产同步任务管理，数据能力由 Milestone 1 提供。"
    />
  ),
})

const findingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/findings',
  component: () => (
    <PlaceholderPage
      title="漏洞中心"
      milestone="Milestone 4"
      description="跨战役漏洞聚合、状态流转看板、证据胶囊预览与一键 0-Token 复测，评测能力由 Milestone 2 提供。"
    />
  ),
})

const playbooksRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/playbooks',
  component: () => (
    <PlaceholderPage
      title="确定性剧本库"
      milestone="Milestone 4"
      description="管理 AI 自动编译或手工编写的 NemesisX YAML 剧本，在线调试并查看三态复测结果，执行器由 Milestone 2 提供。"
    />
  ),
})

const runnersRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/runners',
  component: () => (
    <PlaceholderPage
      title="执行节点"
      milestone="Milestone 4"
      description="分布式 nemesis-node 节点列表、心跳与负载监控、一次性 Bootstrap Token 签发，接入能力由 Milestone 2 提供。"
    />
  ),
})

const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/settings',
  component: () => (
    <PlaceholderPage
      title="系统与工作空间设置"
      milestone="Milestone 4"
      description="成员与 RBAC 管理、凭证保险箱、LLM 路由池健康状态、通知渠道与审计日志，权限底座由 Milestone 1 提供。"
    />
  ),
})

const routeTree = rootRoute.addChildren([
  indexRoute,
  engagementsRoute,
  assetsRoute,
  findingsRoute,
  playbooksRoute,
  runnersRoute,
  settingsRoute,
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
