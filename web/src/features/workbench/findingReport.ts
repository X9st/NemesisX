import type { FindingEvidenceRequest, FindingOut } from '@/api/types'

export const FINDING_REPORT_SECTIONS = [
  '漏洞描述',
  '前置条件',
  '复现步骤',
  '危害',
  '修复与建议',
] as const

const SECTION_RE =
  /^#{1,6}\s*(?:\d+[.、]\s*)?(漏洞描述|前置条件|复现步骤|危害|修复与建议)\s*$/gm
const URL_RE = /https?:\/\/[^\s"'<>，。；;、,)\]]+/
const METHOD_RE = /\b(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(\S+)/

export function extractReportSections(markdown: string | null | undefined): Record<string, string> {
  if (!markdown) {
    return {}
  }
  const matches = [...markdown.matchAll(SECTION_RE)]
  const sections: Record<string, string> = {}
  matches.forEach((match, index) => {
    const title = match[1] ?? ''
    const start = (match.index ?? 0) + match[0].length
    const end = index + 1 < matches.length ? (matches[index + 1].index ?? markdown.length) : markdown.length
    const body = markdown.slice(start, end).trim()
    if (title && (!sections[title] || (body && !sections[title]))) {
      sections[title] = body
    }
  })
  return sections
}

function shellQuote(value: string): string {
  return `'${value.replace(/'/g, `'\\''`)}'`
}

function buildRawHttpRequest(
  method: string,
  url: string,
  headers: Record<string, string>,
  body: string,
): string {
  let path = '/'
  let host = ''
  try {
    const parsed = new URL(url)
    path = `${parsed.pathname || '/'}${parsed.search}`
    host = parsed.host
  } catch {
    path = url || '/'
  }
  const lines = [`${method.toUpperCase()} ${path} HTTP/1.1`]
  if (host) {
    lines.push(`Host: ${host}`)
  }
  for (const [key, value] of Object.entries(headers)) {
    lines.push(`${key}: ${value}`)
  }
  if (body) {
    lines.push('', body)
  }
  return lines.join('\n')
}

function buildCurlCommand(
  method: string,
  url: string,
  headers: Record<string, string>,
  body: string,
): string {
  const parts = ['curl', '-sS', '-X', method.toUpperCase(), shellQuote(url)]
  for (const [key, value] of Object.entries(headers)) {
    parts.push('-H', shellQuote(`${key}: ${value}`))
  }
  if (body) {
    parts.push('--data-raw', shellQuote(body))
  }
  return parts.join(' ')
}

function requestFromText(finding: FindingOut): FindingEvidenceRequest | null {
  const text = `${finding.description_md ?? ''}\n${finding.remediation_md ?? ''}\n${finding.report_md ?? ''}`
  const methodMatch = METHOD_RE.exec(text)
  const urlMatch = URL_RE.exec(text)
  const url = finding.evidence_request?.url?.trim() || urlMatch?.[0]?.trim() || ''
  if (!url) {
    return null
  }
  const method = finding.evidence_request?.method ?? methodMatch?.[1] ?? 'GET'
  return {
    method: method.toUpperCase(),
    url,
    headers: finding.evidence_request?.headers ?? {},
    body: finding.evidence_request?.body ?? '',
    status_code: finding.evidence_request?.status_code ?? null,
    evidence_sha256: finding.evidence_request?.evidence_sha256 ?? null,
  }
}

/** Resolve the real triggering request for a finding (never returns empty url). */
export function buildFindingReplayRequest(
  finding: FindingOut,
  checkpoint?: { payload?: Record<string, unknown> } | null,
): FindingEvidenceRequest | null {
  const evidence = finding.evidence_request
  if (evidence && typeof evidence.url === 'string' && evidence.url.trim()) {
    return {
      method: (evidence.method ?? 'GET').toUpperCase(),
      url: evidence.url.trim(),
      headers: evidence.headers ?? {},
      body: evidence.body ?? '',
      status_code: evidence.status_code ?? null,
      evidence_sha256: evidence.evidence_sha256 ?? null,
    }
  }
  const payload = checkpoint?.payload ?? {}
  const args =
    typeof payload.arguments === 'object' && payload.arguments !== null
      ? (payload.arguments as Record<string, unknown>)
      : {}
  const argUrl = typeof args.url === 'string' ? args.url.trim() : ''
  if (argUrl) {
    return {
      method: typeof args.method === 'string' ? args.method.toUpperCase() : 'GET',
      url: argUrl,
      headers:
        typeof args.headers === 'object' && args.headers !== null
          ? Object.fromEntries(
              Object.entries(args.headers as Record<string, unknown>).map(([k, v]) => [
                k,
                String(v),
              ]),
            )
          : {},
      body: typeof args.body === 'string' ? args.body : '',
    }
  }
  return requestFromText(finding)
}

export function buildFindingReportMarkdown(finding: FindingOut): string {
  if (finding.report_md?.trim()) {
    return finding.report_md.trim()
  }
  const description = (finding.description_md ?? '').trim()
  const remediationMd = (finding.remediation_md ?? '').trim()
  const sections = extractReportSections(description)
  const hasAllSections = FINDING_REPORT_SECTIONS.every((name) => sections[name]?.trim())
  if (hasAllSections) {
    return description
  }
  const request = buildFindingReplayRequest(finding)
  const descriptionText =
    sections['漏洞描述']?.trim() ||
    (description && Object.keys(sections).length === 0 ? description : '') ||
    `在目标系统发现「${finding.vuln_class}」类型漏洞：${finding.title}，攻击者可结合业务上下文触发异常响应。`
  const needsAuth = Boolean(
    request &&
      Object.keys(request.headers ?? {}).some((key) =>
        ['cookie', 'authorization', 'x-auth-token', 'x-api-key'].includes(key.toLowerCase()),
      ),
  )
  const precondition =
    sections['前置条件']?.trim() ||
    (needsAuth
      ? '需要具备有效的登录会话或认证凭据（复现请求中已携带对应 Cookie/Authorization 请求头）。'
      : '无需登录，攻击者可匿名访问目标接口；仅需能够通过网络访问目标地址。')
  const requestBlocks = request
    ? [
        '### 原始 HTTP 请求包（可直接复制到 Burp Suite Repeater）',
        '```http',
        buildRawHttpRequest(request.method ?? 'GET', request.url, request.headers ?? {}, request.body ?? ''),
        '```',
        '',
        '### curl 验证命令',
        '```bash',
        buildCurlCommand(request.method ?? 'GET', request.url, request.headers ?? {}, request.body ?? ''),
        '```',
      ].join('\n')
    : '```bash\n# 暂无可自动回放的 HTTP 请求，请在「HTTP 流量」标签页中构造并重放请求\n```'
  const steps =
    sections['复现步骤']?.trim() ||
    [
      `1. 向 \`${request?.url ?? '目标接口'}\` 发起 \`${(request?.method ?? 'GET').toUpperCase()}\` 请求。`,
      `2. 核对响应状态码${request?.status_code ? `为 \`${request.status_code}\`` : ''}且返回体包含预期敏感字段或异常数据。`,
      '3. 使用低权限或匿名身份重复请求，确认漏洞可稳定复现。',
    ].join('\n')
  const sectionsOut: Record<(typeof FINDING_REPORT_SECTIONS)[number], string> = {
    漏洞描述: descriptionText,
    前置条件: precondition,
    复现步骤: `${steps}\n\n${requestBlocks}`,
    危害:
      sections['危害']?.trim() ||
      '攻击者可利用该漏洞获取未授权的数据或功能访问权限，可能导致敏感信息泄露、业务数据被篡改或系统完整性受损。',
    修复与建议:
      sections['修复与建议']?.trim() ||
      remediationMd ||
      '对相关接口实施严格的服务端鉴权、输入校验与最小权限控制，并补充自动化回归测试。',
  }
  return FINDING_REPORT_SECTIONS.map((name) => `## ${name}\n${sectionsOut[name]}`).join('\n\n')
}
