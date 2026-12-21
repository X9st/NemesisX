/**
 * Client-side mirror of the Control Plane scope derivation
 * (`services/control-plane/app/domain/services/scope_service.py::_extract_hosts`).
 *
 * Used purely for live preview + anti-footgun validation in the engagement forms:
 * URLs → IPv4 → domains, deduplicated in discovery order, lowercased.
 */

const URL_SOURCE = String.raw`https?://[^\s<>"'，。；;）)\]]+`
const IPV4_SOURCE = String.raw`(?<![\d.])((?:\d{1,3}\.){3}\d{1,3})(?![\d.])`
const DOMAIN_SOURCE = String.raw`(?<![@\w.-])((?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,24})(?![\w.-])`

const URL_TRAILING = /[.,;:!?)）】]+$/

function isValidIpv4(value: string): boolean {
  const parts = value.split('.')
  if (parts.length !== 4) {
    return false
  }
  return parts.every((part) => {
    if (!/^\d{1,3}$/.test(part)) {
      return false
    }
    if (part.length > 1 && part.startsWith('0')) {
      return false
    }
    return Number(part) <= 255
  })
}

function normalizeHost(raw: string): string {
  return raw.trim().replace(/^\.+/, '').replace(/\.+$/, '').toLowerCase()
}

/** True for IPv4 / IPv6 literals (rendered as exact scope rules, not wildcards). */
export function isIpHost(host: string): boolean {
  if (host.includes(':')) {
    return true
  }
  return isValidIpv4(host)
}

/**
 * Extract allow-list hosts from free-form target / instruction text.
 * Mirrors backend order: URLs first, then IPv4 literals, then bare domains.
 * Emails such as `user@example.com` are ignored (same lookbehind as backend).
 */
export function extractScopeHosts(text: string): string[] {
  if (!text) {
    return []
  }
  const hosts: string[] = []
  const seen = new Set<string>()
  const add = (raw: string): void => {
    const cleaned = normalizeHost(raw)
    if (!cleaned || seen.has(cleaned)) {
      return
    }
    seen.add(cleaned)
    hosts.push(cleaned)
  }

  const urlPattern = new RegExp(URL_SOURCE, 'gi')
  for (const match of text.matchAll(urlPattern)) {
    const raw = match[0].replace(URL_TRAILING, '')
    try {
      const parsed = new URL(raw)
      if (parsed.hostname) {
        add(parsed.hostname.replace(/^\[/, '').replace(/\]$/, ''))
      }
    } catch {
      // Malformed URL: skip, mirroring urlsplit error handling on the backend.
    }
  }

  const ipv4Pattern = new RegExp(IPV4_SOURCE, 'g')
  for (const match of text.matchAll(ipv4Pattern)) {
    const candidate = match[1] ?? ''
    if (isValidIpv4(candidate)) {
      add(candidate)
    }
  }

  const domainPattern = new RegExp(DOMAIN_SOURCE, 'g')
  for (const match of text.matchAll(domainPattern)) {
    add(match[1] ?? '')
  }

  return hosts
}

/**
 * Append hosts not already present in `target` as new lines (trimming trailing
 * whitespace). Returns `target` unchanged when every host is already covered.
 */
export function appendScopeHosts(target: string, hosts: readonly string[]): string {
  const existing = new Set(extractScopeHosts(target))
  const additions: string[] = []
  for (const raw of hosts) {
    const host = normalizeHost(raw)
    if (!host || existing.has(host)) {
      continue
    }
    existing.add(host)
    additions.push(host)
  }
  if (additions.length === 0) {
    return target
  }
  const base = target.replace(/\s+$/, '')
  return base ? `${base}\n${additions.join('\n')}` : additions.join('\n')
}
