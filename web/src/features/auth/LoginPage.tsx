import { useState, type FormEvent } from 'react'
import { useNavigate, useSearch } from '@tanstack/react-router'
import { LogIn, ShieldCheck, UserPlus } from 'lucide-react'

import { login, register } from '@/api/auth'
import { Button } from '@/components/ui/Button'
import { Field, Input } from '@/components/ui/Field'
import { Notice } from '@/components/ui/Notice'
import { errorMessage } from '@/lib/errors'
import { useAuthStore } from '@/stores/authStore'

type Mode = 'login' | 'register'

const HIGHLIGHTS = [
  '四层安全护栏：授权范围校验、仅信息收集拦截、熔断降速与 WAF 感知',
  '随时回溯：从任意步骤新建探索路径，并行尝试不同思路',
  'PoC 复测脚本：确定性验证漏洞是否修复，0 Token 消耗',
] as const

export function LoginPage() {
  const navigate = useNavigate()
  const search = useSearch({ strict: false }) as { redirect?: string; expired?: string }
  const redirectTarget =
    typeof search.redirect === 'string' &&
    search.redirect.startsWith('/') &&
    !search.redirect.startsWith('//')
      ? search.redirect
      : '/'
  const expiredNotice = search.expired === '1'
  const setSession = useAuthStore((state) => state.setSession)
  const [mode, setMode] = useState<Mode>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const onSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault()
    setError(null)
    if (!email.trim() || !password) {
      setError('请输入邮箱与密码')
      return
    }
    if (mode === 'register' && !displayName.trim()) {
      setError('请输入显示名称')
      return
    }
    setPending(true)
    try {
      const response =
        mode === 'login'
          ? await login({ email: email.trim(), password })
          : await register({ email: email.trim(), password, display_name: displayName.trim() })
      setSession({ token: response.access_token, user: response.user })
      if (redirectTarget === '/') {
        void navigate({ to: '/' })
      } else {
        window.location.assign(redirectTarget)
      }
    } catch (err) {
      setError(errorMessage(err, mode === 'login' ? '登录失败' : '注册失败'))
    } finally {
      setPending(false)
    }
  }

  const switchMode = (): void => {
    setMode((current) => (current === 'login' ? 'register' : 'login'))
    setError(null)
  }

  return (
    <div className="flex min-h-dvh w-full bg-canvas text-ink">
      <div className="hidden w-1/2 flex-col justify-between border-r border-line bg-panel p-10 lg:flex">
        <div>
          <p className="font-mono text-xs font-bold tracking-[0.24em] text-accent">NEMESISX</p>
          <h1 className="mt-6 max-w-md text-2xl leading-tight font-semibold tracking-tight text-ink">
            面向授权测试的 AI 原生安全工作台
          </h1>
          <p className="mt-3 max-w-md text-sm leading-relaxed text-ink-muted">
            把每一次渗透任务当作可回溯、可分支、可复测的工程项目来管理。
          </p>
        </div>
        <ul className="flex flex-col gap-3">
          {HIGHLIGHTS.map((item) => (
            <li key={item} className="flex items-start gap-2 text-xs leading-relaxed text-ink-muted">
              <ShieldCheck className="mt-0.5 size-3.5 shrink-0 text-accent" aria-hidden="true" />
              {item}
            </li>
          ))}
        </ul>
        <p className="font-mono text-[11px] text-ink-subtle">control-plane · /api/v1</p>
      </div>

      <div className="flex flex-1 items-center justify-center p-6">
        <div className="w-full max-w-sm">
          <div className="mb-6">
            <p className="font-mono text-[11px] tracking-[0.18em] text-ink-subtle uppercase">
              {mode === 'login' ? '账号登录' : '新账号注册'}
            </p>
            <h2 className="mt-1 text-lg font-semibold tracking-tight text-ink">
              {mode === 'login' ? '登录工作台' : '注册新账号'}
            </h2>
            <p className="mt-1 text-xs text-ink-muted">
              {mode === 'login'
                ? '使用工作台账号登录，所有操作按工作空间角色权限控制。'
                : '首次注册的账号将成为系统管理员，可创建工作空间并邀请成员。'}
            </p>
          </div>

          <form onSubmit={onSubmit} className="flex flex-col gap-3" noValidate>
            {mode === 'register' ? (
              <Field label="显示名称" htmlFor="login-display-name">
                <Input
                  id="login-display-name"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  autoComplete="name"
                  placeholder="例如：红队-张工"
                />
              </Field>
            ) : null}
            <Field label="邮箱" htmlFor="login-email">
              <Input
                id="login-email"
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                autoComplete="email"
                placeholder="operator@example.com"
              />
            </Field>
            <Field label="密码" htmlFor="login-password">
              <Input
                id="login-password"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                placeholder="••••••••"
              />
            </Field>

            {expiredNotice ? (
              <Notice tone="warn">登录已过期，请重新登录</Notice>
            ) : null}
            {error ? <Notice tone="danger">{error}</Notice> : null}

            <Button
              type="submit"
              variant="primary"
              loading={pending}
              icon={
                mode === 'login' ? (
                  <LogIn className="size-3.5" aria-hidden="true" />
                ) : (
                  <UserPlus className="size-3.5" aria-hidden="true" />
                )
              }
              className="mt-1 h-9 w-full"
            >
              {mode === 'login' ? '登录' : '注册并登录'}
            </Button>
          </form>

          <button
            type="button"
            onClick={switchMode}
            className="mt-4 w-full text-center text-xs text-ink-muted transition-colors duration-150 hover:text-accent"
          >
            {mode === 'login' ? '还没有账号？注册新账号' : '已有账号？返回登录'}
          </button>
        </div>
      </div>
    </div>
  )
}
