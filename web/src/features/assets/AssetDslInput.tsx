import { useState, type KeyboardEvent } from 'react'
import { ChevronUp, Search, SlidersHorizontal } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Notice } from '@/components/ui/Notice'
import { Textarea } from '@/components/ui/Field'
import { cn } from '@/components/ui/cn'

export const DSL_FIELDS = [
  'type',
  'host',
  'port',
  'tag',
  'tech',
  'source',
  'risk',
  'has_finding',
] as const

const DSL_FIELD_TITLES: Record<string, string> = {
  type: '资产类型',
  host: '主机名',
  port: '端口',
  tag: '标签',
  tech: '技术栈',
  source: '来源',
  risk: '风险评分',
  has_finding: '是否关联漏洞',
}

export const DSL_OPERATORS = [
  '=',
  '!=',
  '~',
  '>',
  '>=',
  '<',
  '<=',
  'IN',
  'AND',
  'OR',
  'NOT',
  '(',
  ')',
] as const

export const DSL_MAX_LENGTH = 4096

/** Matches every asset (risk score is always >= 0); used for the default list. */
export const ALL_ASSETS_QUERY = 'risk >= 0'

const TRAILING_OPERATOR = /(\bAND|\bOR|\bNOT|\bIN|~|!=|>=|<=|=|>|<)\s*$/i

/** Client-side lexical sanity check before hitting the DSL compiler. */
export function validateAssetDsl(query: string): string | null {
  const trimmed = query.trim()
  if (!trimmed) {
    return '筛选条件不能为空'
  }
  if (trimmed.length > DSL_MAX_LENGTH) {
    return `筛选条件过长（上限 ${DSL_MAX_LENGTH} 字符）`
  }
  let depth = 0
  let quote: '"' | "'" | null = null
  for (let index = 0; index < trimmed.length; index += 1) {
    const char = trimmed[index]
    if (quote) {
      if (char === quote && trimmed[index - 1] !== '\\') {
        quote = null
      }
      continue
    }
    if (char === '"' || char === "'") {
      quote = char
      continue
    }
    if (char === '(') {
      depth += 1
    } else if (char === ')') {
      depth -= 1
      if (depth < 0) {
        return `第 ${index + 1} 个字符处存在多余的右括号`
      }
    }
  }
  if (quote) {
    return '引号未闭合：请检查双引号 / 单引号是否成对'
  }
  if (depth > 0) {
    return '括号未闭合：缺少右括号 ")"'
  }
  if (TRAILING_OPERATOR.test(trimmed)) {
    return '筛选条件不能以运算符结尾'
  }
  return null
}

interface AssetDslInputProps {
  onSubmit: (query: string) => void
  loading?: boolean
  initialValue?: string
  disabled?: boolean
}

export function AssetDslInput({
  onSubmit,
  loading = false,
  initialValue = '',
  disabled = false,
}: AssetDslInputProps) {
  const [value, setValue] = useState(initialValue)
  const [error, setError] = useState<string | null>(null)
  const [expanded, setExpanded] = useState(false)

  const submit = (): void => {
    const trimmed = value.trim()
    if (!trimmed) {
      setError(null)
      onSubmit(ALL_ASSETS_QUERY)
      return
    }
    const message = validateAssetDsl(value)
    if (message) {
      setError(message)
      return
    }
    setError(null)
    onSubmit(trimmed)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault()
      submit()
    }
  }

  const insertToken = (token: string): void => {
    setValue((current) => {
      if (!current) {
        return token
      }
      return current.endsWith(' ') ? `${current}${token}` : `${current} ${token}`
    })
  }

  return (
    <div className="flex flex-col gap-2 rounded-xl border border-slate-200/80 bg-white p-2.5">
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-0 flex-1">
          <label htmlFor="asset-dsl-input" className="sr-only">
            高级筛选
          </label>
          <Textarea
            id="asset-dsl-input"
            rows={expanded ? 3 : 1}
            value={value}
            onChange={(event) => {
              setValue(event.target.value)
              if (error) {
                setError(null)
              }
            }}
            onKeyDown={onKeyDown}
            disabled={disabled}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? 'asset-dsl-error' : undefined}
            placeholder={
              expanded
                ? '示例: type = "WEB_APP" AND tech ~ "spring"'
                : '搜索资产，示例: type = "WEB_APP"；留空显示全部资产'
            }
            className={cn('min-h-10 bg-white py-2', !expanded && 'font-sans')}
          />
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <Button
            variant="primary"
            loading={loading}
            disabled={disabled}
            icon={<Search className="size-3.5" aria-hidden="true" />}
            onClick={submit}
          >
            检索
          </Button>
          <Button
            variant="ghost"
            disabled={disabled}
            aria-expanded={expanded}
            aria-controls="asset-dsl-advanced"
            icon={
              expanded ? (
                <ChevronUp className="size-3.5" aria-hidden="true" />
              ) : (
                <SlidersHorizontal className="size-3.5" aria-hidden="true" />
              )
            }
            onClick={() => setExpanded((current) => !current)}
          >
            {expanded ? '收起高级筛选' : '高级筛选'}
          </Button>
        </div>
      </div>

      {error ? (
        <div id="asset-dsl-error">
          <Notice tone="danger">{error}</Notice>
        </div>
      ) : null}

      {expanded ? (
        <div id="asset-dsl-advanced" className="flex flex-col gap-2 border-t border-slate-200/70 pt-2">
          <div className="flex flex-wrap items-center gap-1">
            <span className="mr-1 text-[12px] text-slate-600">字段（点击插入）</span>
            {DSL_FIELDS.map((field) => (
              <button
                key={field}
                type="button"
                title={DSL_FIELD_TITLES[field] ?? field}
                onClick={() => insertToken(field)}
                disabled={disabled}
                className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[12px] text-slate-700 transition-colors duration-150 hover:border-slate-300 hover:text-slate-900 disabled:opacity-40"
              >
                {field}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-1">
            <span className="mr-1 text-[12px] text-slate-600">运算符（点击插入）</span>
            {DSL_OPERATORS.map((operator) => (
              <button
                key={operator}
                type="button"
                onClick={() => insertToken(operator)}
                disabled={disabled}
                className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[12px] text-slate-700 transition-colors duration-150 hover:border-slate-300 hover:text-slate-900 disabled:opacity-40"
              >
                {operator}
              </button>
            ))}
          </div>
          <p className="text-[13px] text-slate-600">
            示例：<span className="font-mono">type = "WEB_APP" AND tech ~ "spring"</span>
            <span className="mx-1.5">·</span>
            支持 AND / OR / NOT / 括号组合，风险分可用{' '}
            <span className="font-mono">risk &gt;= 7</span>，Ctrl / ⌘ + Enter 快捷提交
          </p>
        </div>
      ) : null}
    </div>
  )
}
