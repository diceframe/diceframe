export interface ApiRequestInit extends RequestInit {
  timeoutMs?: number
}

const GET_CACHE_RULES: Array<{ pattern: RegExp; ttlMs: number }> = [
  { pattern: /^\/(?:modules|plugins)\/marketplace(?:\?|$)/, ttlMs: 90_000 },
  { pattern: /^\/(?:rules|worlds|world-templates|adventures|gameplays|modules|plugins|plugins\/(?:content|themes|tools|ui-extensions)|character-cards|lorebooks|lorebook\/(?:books|worlds)|creator\/projects|config)(?:\?|$)/, ttlMs: 30_000 },
  { pattern: /^\/games(?:\?|$)/, ttlMs: 15_000 },
]

const PEEK_ONLY_PATTERNS: RegExp[] = [
  /^\/games\/[^/?]+(?:\?|$)/,
]

// Non-GET endpoints that are read-only infrastructure calls (e.g. SSE ticket
// issuing) and must not invalidate cached GET responses.
const READ_ONLY_MUTATION_PATTERNS: RegExp[] = [
  /^\/games\/[^/?#]+\/sse-ticket(?:\?|$)/,
]

export const getResponseCache = new Map<string, { value: unknown; expiresAt: number }>()
export const getInFlight = new Map<string, Promise<unknown>>()
const networkListeners = new Set<(count: number) => void>()
let activeGetRequests = 0
let cacheEpoch = 0

export function getCacheEpoch(): number {
  return cacheEpoch
}

export function isPeekOnlyCachePath(path: string): boolean {
  return PEEK_ONLY_PATTERNS.some(re => re.test(path))
}

export function setActiveGetDelta(delta: number): void {
  activeGetRequests = Math.max(0, activeGetRequests + delta)
  for (const fn of networkListeners) fn(activeGetRequests)
}

export function subscribeActiveGets(listener: (count: number) => void): () => void {
  networkListeners.add(listener)
  listener(activeGetRequests)
  return () => { networkListeners.delete(listener) }
}

export function defaultGetTimeoutMs(path: string): number {
  if (/\/marketplace(?:\?|$)/.test(path)) return 20_000
  return 15_000
}

export function cacheTtlForPath(path: string): number {
  for (const rule of GET_CACHE_RULES) {
    if (rule.pattern.test(path)) return rule.ttlMs
  }
  return 0
}

function cacheKeyPath(key: string): string {
  const apiIndex = key.indexOf('/api/')
  return apiIndex >= 0 ? key.slice(apiIndex) : key
}

function cacheKeyMatchesPrefix(key: string, prefix: string): boolean {
  return cacheKeyPath(key).includes(prefix)
}

export function invalidateApiCache(prefix?: string): void {
  cacheEpoch += 1
  if (!prefix) {
    getResponseCache.clear()
    getInFlight.clear()
    return
  }
  for (const key of Array.from(getResponseCache.keys())) {
    if (cacheKeyMatchesPrefix(key, prefix)) getResponseCache.delete(key)
  }
  for (const key of Array.from(getInFlight.keys())) {
    if (cacheKeyMatchesPrefix(key, prefix)) getInFlight.delete(key)
  }
}

/**
 * Resolve which cached GET prefix a non-GET request should invalidate.
 *
 * Returns null for read-only infrastructure POSTs (no invalidation), a path
 * prefix for resource-scoped invalidation, or 'all' when the request path has
 * no resource segment and only a global clear is safe.
 */
export function mutationInvalidationScope(path: string): string | 'all' | null {
  const cleanPath = path.split('?')[0] || ''
  if (READ_ONLY_MUTATION_PATTERNS.some(re => re.test(path))) return null
  const segment = cleanPath.split('/').filter(Boolean)[0] || ''
  if (!segment) return 'all'
  if (segment === 'lorebooks' || segment === 'lorebook') return '/lorebook'
  return `/${segment}`
}

export function extractGameKeyFromPath(path: string): string {
  const m = path.match(/\/games\/([^/?#]+)/)
  if (!m) return ''
  try { return decodeURIComponent(m[1] || '') } catch { return m[1] || '' }
}

export function isDelegateRequest(path: string): boolean {
  return /[?&]delegate=(?:1|true|yes)(?:&|$)/u.test(path)
}

export function extractFilename(res: Response, fallback: string): string {
  const cd = res.headers.get('Content-Disposition') || ''
  const utf = cd.match(/filename\*=UTF-8''([^;\n]+)/i)
  if (utf?.[1]) {
    try { return decodeURIComponent(utf[1].trim()) } catch { /* ignore */ }
  }
  const plain = cd.match(/filename="?([^";\n]+)"?/i)
  return plain?.[1] ? plain[1].trim() : fallback
}
