import { useState, type KeyboardEvent } from 'react'
import { Search } from 'lucide-react'

import { Button } from '@/components/ui/Button'
import { Notice } from '@/components/ui/Notice'
import { Textarea } from '@/components/ui/Field'

export const DSL_FIELDS = [
  'asset_type',
  'identifier',
  'normalized_host',
  'tags',
  'tech_stack',
  'risk_score',
  'source',
  'has_finding',
] as const

export const DSL_OPERATORS = ['=', '!=', 'contains', 'starts_with', 'in', '>', '>=', '<', '<=', '&&', '||', '(', ')'] as const

export const DSL_MAX_LENGTH = 4096

const TRAILING_OPERATOR =
  /(&&|\|\||!=|>=|<=|=|>|<|\bcontains|\bstarts_with|\bin)\s*$/i

/** Client-side lexical sanity check before hitting the DSL compiler. */
export function validateAssetDsl(query: string): string | null {
  const trimmed = query.trim()
  if (!trimmed) {
    return '检索表达式不能为空'
  }
  if (trimmed.length > DSL_MAX_LENGTH) {
    return `检索表达式过长（上限 ${DSL_MAX_LENGTH} 字符）`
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
    return '表达式不能以运算符结尾'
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

  const submit = (): void => {
    const message = validateAssetDsl(value)
    if (message) {
      setError(message)
      return
    }
    setError(null)
    onSubmit(value.trim())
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
    <div className="flex flex-col gap-2 rounded-lg border border-line bg-panel p-3">
      <div className="flex items-center justify-between gap-2">
        <label htmlFor="asset-dsl-input" className="text-xs font-medium text-ink">
          资产检索 DSL
        </label>
        <span className="font-mono text-[10px] text-ink-subtle">Ctrl / ⌘ + Enter 提交</span>
      </div>

      <Textarea
        id="asset-dsl-input"
        rows={2}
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
        placeholder={'asset_type = WEB_APP && tags contains "prod"'}
        className="min-h-16"
      />

      {error ? (
        <div id="asset-dsl-error">
          <Notice tone="danger">{error}</Notice>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-1">
        <span className="mr-1 text-[10px] text-ink-subtle">字段</span>
        {DSL_FIELDS.map((field) => (
          <button
            key={field}
            type="button"
            onClick={() => insertToken(field)}
            disabled={disabled}
            className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-ink-muted transition-colors duration-150 hover:border-line-strong hover:text-ink disabled:opacity-40"
          >
            {field}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <span className="mr-1 text-[10px] text-ink-subtle">运算符</span>
        {DSL_OPERATORS.map((operator) => (
          <button
            key={operator}
            type="button"
            onClick={() => insertToken(operator)}
            disabled={disabled}
            className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-ink-muted transition-colors duration-150 hover:border-line-strong hover:text-ink disabled:opacity-40"
          >
            {operator}
          </button>
        ))}
      </div>

      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] text-ink-subtle">
          示例：<span className="font-mono">asset_type = WEB_APP &amp;&amp; risk_score &gt;= 7</span>
        </p>
        <Button
          variant="primary"
          loading={loading}
          disabled={disabled}
          icon={<Search className="size-3.5" aria-hidden="true" />}
          onClick={submit}
        >
          检索
        </Button>
      </div>
    </div>
  )
}
