/** Formatting helpers shared across the workbench. */

const PAD = (value: number): string => String(value).padStart(2, '0')

export function shortId(id: string | null | undefined, length = 8): string {
  if (!id) {
    return '—'
  }
  return id.length <= length ? id : id.slice(0, length)
}

function toDate(value: string | null | undefined): Date | null {
  if (!value) {
    return null
  }
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

export function formatDateTime(value: string | null | undefined): string {
  const date = toDate(value)
  if (!date) {
    return '—'
  }
  return `${date.getFullYear()}-${PAD(date.getMonth() + 1)}-${PAD(date.getDate())} ${PAD(date.getHours())}:${PAD(date.getMinutes())}:${PAD(date.getSeconds())}`
}

/** Compact list timestamp, e.g. `12-19 13:38`. */
export function formatCompactDateTime(value: string | null | undefined): string {
  const date = toDate(value)
  if (!date) {
    return '—'
  }
  return `${PAD(date.getMonth() + 1)}-${PAD(date.getDate())} ${PAD(date.getHours())}:${PAD(date.getMinutes())}`
}

/** Compact compact number for token counters: 12.4K / 3.2M / 1.1B. */
export function formatCompactNumber(value: number): string {
  if (!Number.isFinite(value)) {
    return '—'
  }
  const abs = Math.abs(value)
  const trim = (n: number): string => n.toFixed(1).replace(/\.0$/, '')
  if (abs >= 1_000_000_000) {
    return `${trim(value / 1_000_000_000)}B`
  }
  if (abs >= 1_000_000) {
    return `${trim(value / 1_000_000)}M`
  }
  if (abs >= 1_000) {
    return `${trim(value / 1_000)}K`
  }
  return String(Math.round(value))
}

function readTokenCount(
  usage: Record<string, unknown> | null | undefined,
  keys: readonly string[],
): number {
  if (!usage) {
    return 0
  }
  for (const key of keys) {
    const value = usage[key]
    if (typeof value === 'number' && Number.isFinite(value)) {
      return Math.max(0, value)
    }
  }
  return 0
}

export interface TokenUsageBreakdown {
  input: string
  cached: string
  output: string
  text: string
}

/**
 * Normalize a free-form `token_usage` blob into the three-part breakdown
 * `入 {input} · 缓 {cached} · 出 {output}`. Missing fields default to `0`.
 */
export function tokenUsageParts(
  usage: Record<string, unknown> | null | undefined,
): TokenUsageBreakdown {
  const input = formatCompactNumber(readTokenCount(usage, ['prompt_tokens', 'input_tokens']))
  const cached = formatCompactNumber(readTokenCount(usage, ['cached_tokens']))
  const output = formatCompactNumber(readTokenCount(usage, ['completion_tokens', 'output_tokens']))
  return {
    input,
    cached,
    output,
    text: `入 ${input} · 缓 ${cached} · 出 ${output}`,
  }
}

/** Format `token_usage` as `入 12.4K · 缓 1.2K · 出 3.2K`. */
export function formatTokenUsage(usage: Record<string, unknown> | null | undefined): string {
  return tokenUsageParts(usage).text
}

/** Compact elapsed duration, e.g. `3h 4m` / `12m` / `45s`. */
export function formatCompactDuration(totalSeconds: number | null | undefined): string {
  if (totalSeconds === null || totalSeconds === undefined || !Number.isFinite(totalSeconds)) {
    return '—'
  }
  const seconds = Math.max(0, Math.floor(totalSeconds))
  const days = Math.floor(seconds / 86_400)
  const hours = Math.floor((seconds % 86_400) / 3_600)
  const minutes = Math.floor((seconds % 3_600) / 60)
  if (days > 0) {
    return hours > 0 ? `${days}d ${hours}h` : `${days}d`
  }
  if (hours > 0) {
    return minutes > 0 ? `${hours}h ${minutes}m` : `${hours}h`
  }
  if (minutes > 0) {
    return `${minutes}m`
  }
  return `${seconds}s`
}

export function formatTime(value: string | null | undefined): string {
  const date = toDate(value)
  if (!date) {
    return '—'
  }
  return `${PAD(date.getHours())}:${PAD(date.getMinutes())}:${PAD(date.getSeconds())}`
}

export function formatRelativeTime(value: string | null | undefined): string {
  const date = toDate(value)
  if (!date) {
    return '—'
  }
  const diffMs = Date.now() - date.getTime()
  const diffSec = Math.round(diffMs / 1000)
  if (diffSec < 60) {
    return '刚刚'
  }
  const diffMin = Math.round(diffSec / 60)
  if (diffMin < 60) {
    return `${diffMin} 分钟前`
  }
  const diffHour = Math.round(diffMin / 60)
  if (diffHour < 24) {
    return `${diffHour} 小时前`
  }
  const diffDay = Math.round(diffHour / 24)
  if (diffDay < 30) {
    return `${diffDay} 天前`
  }
  return formatDateTime(value)
}

export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) {
    return '—'
  }
  if (ms < 1000) {
    return `${Math.round(ms)} ms`
  }
  return `${(ms / 1000).toFixed(2)} s`
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return '—'
  }
  if (bytes < 1024) {
    return `${Math.round(bytes)} B`
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  if (bytes < 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  }
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

export function formatNumber(value: number): string {
  if (!Number.isFinite(value)) {
    return '—'
  }
  return value.toLocaleString('zh-CN')
}

/** Best-effort token total from the free-form `token_usage` JSON blob. */
export function summarizeTokens(usage: Record<string, unknown> | null | undefined): string {
  if (!usage) {
    return '0'
  }
  const direct = usage.total_tokens
  if (typeof direct === 'number' && Number.isFinite(direct)) {
    return formatNumber(direct)
  }
  let sum = 0
  for (const value of Object.values(usage)) {
    if (typeof value === 'number' && Number.isFinite(value)) {
      sum += value
    }
  }
  return formatNumber(sum)
}

export function truncate(text: string, max: number): string {
  if (text.length <= max) {
    return text
  }
  return `${text.slice(0, Math.max(0, max - 1))}…`
}
