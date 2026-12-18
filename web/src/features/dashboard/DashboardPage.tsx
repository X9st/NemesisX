import { useQuery } from '@tanstack/react-query'

import { fetchWorkbenchHealth, type HealthResponse } from '@/api/health'

type Tone = 'ok' | 'neutral' | 'danger'

interface ServiceRow {
  name: string
  stack: string
  endpoint: string
  status: string
  tone: Tone
}

const ROADMAP = [
  {
    code: 'M1',
    title: '数据模型与 RBAC',
    detail: 'SQLAlchemy 2.0 异步模型、Argon2id 认证、多租户权限守卫与资产 DSL 编译器。',
  },
  {
    code: 'M2',
    title: '执行节点与安全网关',
    detail: '单二进制 nemesis-node、四重物理防线、沙箱隔离与 0-Token 剧本执行器。',
  },
  {
    code: 'M3',
    title: 'AI 编排与灰盒 SAST',
    detail: '四角色 DAG 状态机、检查点分叉、模型路由池与 Tree-sitter 源码分析。',
  },
  {
    code: 'M4',
    title: '安全 IDE 工作台',
    detail: '三栏分屏、XYFlow 攻击路径画布、Monaco 检视器与实时流量瀑布流。',
  },
  {
    code: 'M5',
    title: '归档与一键部署',
    detail: '.nmx 战役归档导出、跨工作空间恢复与 docker compose 全栈启动。',
  },
] as const

const TONE_DOT: Record<Tone, string> = {
  ok: 'bg-ok',
  neutral: 'bg-ink-subtle',
  danger: 'bg-danger',
}

const TONE_TEXT: Record<Tone, string> = {
  ok: 'text-ok',
  neutral: 'text-ink-muted',
  danger: 'text-danger',
}

function Metric({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="px-5 py-4">
      <p className="text-xs text-ink-subtle">{label}</p>
      <p className={`mt-1 text-sm text-ink ${mono ? 'font-mono text-[13px]' : 'font-medium'}`}>
        {value}
      </p>
    </div>
  )
}

export function DashboardPage() {
  const healthQuery = useQuery<HealthResponse>({
    queryKey: ['healthz', 'workbench'],
    queryFn: ({ signal }) => fetchWorkbenchHealth(signal),
    refetchInterval: 30_000,
  })

  const checking = healthQuery.isPending
  const online = healthQuery.data?.status === 'ok'
  const healthText = checking ? '检测中' : online ? '在线' : '不可达'
  const healthTone: Tone = checking ? 'neutral' : online ? 'ok' : 'danger'

  const services: readonly ServiceRow[] = [
    {
      name: 'Control Plane',
      stack: 'FastAPI · Python',
      endpoint: 'http://127.0.0.1:8000',
      status: 'M0 骨架 · /healthz',
      tone: 'neutral',
    },
    {
      name: 'Execution Node',
      stack: 'Go · nemesis-node',
      endpoint: 'gRPC · mTLS（M2 接入）',
      status: 'M0 骨架 · CLI 启动',
      tone: 'neutral',
    },
    {
      name: 'Workbench',
      stack: 'React 19 · Vite 6',
      endpoint: 'http://127.0.0.1:5173',
      status: online ? `在线 · ${healthQuery.data?.service ?? 'nemesisx-web'}` : healthText,
      tone: healthTone,
    },
  ]

  return (
    <div className="mx-auto w-full max-w-5xl px-6 py-8 md:px-10 md:py-10">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-medium tracking-[0.14em] text-ink-subtle uppercase">
            NemesisX Workbench
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink">总览</h1>
          <p className="mt-2 max-w-xl text-sm text-ink-muted">
            当前为 Milestone 0 脚手架阶段：全局工作台外壳与导航已就绪，各业务模块将在后续里程碑按域接入。
          </p>
        </div>
        <div
          className="inline-flex items-center gap-2 rounded-md border border-line bg-panel px-3 py-1.5 text-xs"
          role="status"
          aria-live="polite"
        >
          <span className={`size-2 rounded-full ${TONE_DOT[healthTone]}`} aria-hidden="true" />
          <span className="text-ink-muted">Workbench</span>
          <span className={`font-medium ${TONE_TEXT[healthTone]}`}>{healthText}</span>
        </div>
      </header>

      <section
        aria-label="工作台关键指标"
        className="mt-8 grid grid-cols-1 divide-y divide-line overflow-hidden rounded-xl border border-line bg-panel sm:grid-cols-3 sm:divide-x sm:divide-y-0"
      >
        <Metric label="当前里程碑" value="M0 · 脚手架" />
        <Metric label="前端栈" value="React 19 · Vite 6" />
        <Metric label="控制面代理" value="/api → 127.0.0.1:8000" mono />
      </section>

      <section className="mt-10" aria-labelledby="services-heading">
        <div className="flex items-baseline justify-between gap-4">
          <h2 id="services-heading" className="text-sm font-semibold tracking-tight text-ink">
            服务骨架
          </h2>
          <span className="text-xs text-ink-subtle">Milestone 0 · 三端独立启动</span>
        </div>
        <ul className="mt-3 divide-y divide-line overflow-hidden rounded-xl border border-line bg-panel">
          {services.map((service) => (
            <li
              key={service.name}
              className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3.5"
            >
              <span
                className={`size-2 shrink-0 rounded-full ${TONE_DOT[service.tone]}`}
                aria-hidden="true"
              />
              <div className="min-w-36">
                <p className="text-sm font-medium text-ink">{service.name}</p>
                <p className="text-xs text-ink-subtle">{service.stack}</p>
              </div>
              <code className="font-mono text-xs text-ink-muted">{service.endpoint}</code>
              <span className={`ml-auto text-xs ${TONE_TEXT[service.tone]}`}>
                {service.status}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <section className="mt-10" aria-labelledby="roadmap-heading">
        <div className="flex items-baseline justify-between gap-4">
          <h2 id="roadmap-heading" className="text-sm font-semibold tracking-tight text-ink">
            后续里程碑
          </h2>
          <span className="text-xs text-ink-subtle">按依赖顺序推进</span>
        </div>
        <ol className="mt-3 divide-y divide-line overflow-hidden rounded-xl border border-line bg-panel">
          {ROADMAP.map((item) => (
            <li key={item.code} className="flex gap-4 px-5 py-3.5">
              <span className="mt-0.5 w-7 shrink-0 font-mono text-xs text-ink-subtle">
                {item.code}
              </span>
              <div>
                <p className="text-sm font-medium text-ink">{item.title}</p>
                <p className="mt-0.5 text-xs leading-relaxed text-ink-muted">{item.detail}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}
