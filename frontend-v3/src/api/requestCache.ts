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

// Non-GET endpoints that are read-only calls (SSE ticket issuing, previews and
// reviews) and must not invalidate cached GET responses.
// Community store management/interaction writes never alter installed /modules; only install does.
const READ_ONLY_MUTATION_PATTERNS: RegExp[] = [
  /^\/modules\/stores\/(?!install(?:\?|$))[^/?#]+(?:\?|$)/,
  /^\/games\/[^/?#]+\/sse-ticket(?:\?|$)/,
  /^\/rules\/ai-draft(?:\?|$)/,
  /^\/content-review\/(?:preview|review)(?:\?|$)/,
  /^\/content\/import\/preview(?:\?|$)/,
  /^\/lorebooks\/(?:import\/preview|activation-preview)(?:\?|$)/,
  /^\/adventures\/script\/(?:preview|review)(?:\?|$)/,
  /^\/games\/[^/?#]+\/(?:dnd5e\/characters|tactical-scenes\/import|foundry\/scenes)\/preview(?:\?|$)/,
]

// Cached GET resources that can be affected by content-wide mutations.
const CONTENT_CACHE_PREFIXES = [
  '/rules',
  '/worlds',
  '/world-templates',
  '/adventures',
  '/gameplays',
  '/lorebooks',
  '/lorebook',
  '/character-cards',
  '/modules',
  '/plugins',
] as const

const LOREBOOK_CACHE_PREFIXES = ['/lorebooks', '/lorebook'] as const

// Mutations whose effects span every cached content endpoint.
const CONTENT_WIDE_MUTATION_PATTERNS: RegExp[] = [
  /^\/content\/import\/commit(?:\?|$)/,
  /^\/content-review\/commit(?:\?|$)/,
  /^\/plugins\/content\/import(?:-all)?(?:\?|$)/,
]

// `/games/...` mutations that are collection actions instead of game-key scoped.
const GAME_COLLECTION_MUTATION_PATHS = new Set([
  '/games/create',
  '/games/create-from-seed',
  '/games/import',
  '/games/batch-delete',
])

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
  if (apiIndex >= 0) return key.slice(apiIndex + 4)
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(key)) {
    try { return new URL(key).pathname || '/' } catch { /* fall through */ }
  }
  return key.startsWith('/') ? key : `/${key}`
}

function normalizePrefix(prefix: string): string {
  const trimmed = prefix.trim()
  if (!trimmed) return ''
  const withSlash = trimmed.startsWith('/') ? trimmed : `/${trimmed}`
  return withSlash.length > 1 ? withSlash.replace(/\/+$/, '') : withSlash
}

function pathWithoutQuery(path: string): string {
  return path.split(/[?#]/, 1)[0] || '/'
}

function cacheKeyMatchesPrefix(key: string, prefix: string): boolean {
  const keyPath = cacheKeyPath(key)
  if (!keyPath.startsWith(prefix)) return false
  if (keyPath.length === prefix.length) return true
  const next = keyPath[prefix.length]
  return next === '/' || next === '?' || next === '#'
}

function cacheKeyMatchesExact(key: string, exactPath: string): boolean {
  return pathWithoutQuery(cacheKeyPath(key)) === exactPath
}

export interface CacheInvalidationTargets {
  prefixes?: readonly string[]
  exact?: readonly string[]
}

export type MutationInvalidationScope = CacheInvalidationTargets | 'all' | null

function invalidateTargets(targets: CacheInvalidationTargets): void {
  const prefixes = (targets.prefixes || []).map(normalizePrefix).filter(Boolean)
  const exact = (targets.exact || []).map(p => pathWithoutQuery(p.startsWith('/') ? p : `/${p}`))
  const matches = (key: string): boolean => (
    prefixes.some(prefix => cacheKeyMatchesPrefix(key, prefix))
    || exact.some(path => cacheKeyMatchesExact(key, path))
  )
  for (const key of Array.from(getResponseCache.keys())) {
    if (matches(key)) getResponseCache.delete(key)
  }
  for (const key of Array.from(getInFlight.keys())) {
    if (matches(key)) getInFlight.delete(key)
  }
}

export function invalidateApiCache(prefix?: string | readonly string[]): void {
  cacheEpoch += 1
  if (prefix === undefined || prefix === '') {
    getResponseCache.clear()
    getInFlight.clear()
    return
  }
  if (typeof prefix === 'string') {
    invalidateTargets({ prefixes: [prefix] })
    return
  }
  if (!prefix.length) return
  invalidateTargets({ prefixes: prefix })
}

export function applyMutationInvalidationScope(scope: MutationInvalidationScope): void {
  if (!scope) return
  cacheEpoch += 1
  if (scope === 'all') {
    getResponseCache.clear()
    getInFlight.clear()
    return
  }
  invalidateTargets(scope)
}

function normalizeMutationPath(path: string): string {
  const apiIndex = path.indexOf('/api/')
  if (apiIndex >= 0) return path.slice(apiIndex + 4)
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(path)) {
    try {
      const parsed = new URL(path)
      return `${parsed.pathname || '/'}${parsed.search}`
    } catch { /* fall through */ }
  }
  return path.startsWith('/') ? path : `/${path}`
}

/**
 * Resolve which cached GET resources a non-GET request should invalidate.
 *
 * Returns null for read-only calls (no invalidation), 'all' when the request
 * path has no resource segment and only a global clear is safe, or a set of
 * boundary-aware path prefixes / exact paths for scoped invalidation.
 */
export function mutationInvalidationScope(path: string): MutationInvalidationScope {
  const normalized = normalizeMutationPath(path)
  if (READ_ONLY_MUTATION_PATTERNS.some(re => re.test(normalized))) return null
  const cleanPath = pathWithoutQuery(normalized)
  const segments = cleanPath.split('/').filter(Boolean)
  const first = segments[0] || ''
  if (!first) return 'all'
  if (CONTENT_WIDE_MUTATION_PATTERNS.some(re => re.test(normalized))) {
    return { prefixes: CONTENT_CACHE_PREFIXES }
  }
  if (first === 'lorebooks' || first === 'lorebook' || first === 'lorebook-bindings') {
    return { prefixes: LOREBOOK_CACHE_PREFIXES }
  }
  if (first === 'games') {
    const gameKey = segments[1] || ''
    if (!gameKey || GAME_COLLECTION_MUTATION_PATHS.has(cleanPath)) {
      return { prefixes: ['/games'] }
    }
    return { prefixes: [`/games/${gameKey}`], exact: ['/games'] }
  }
  return { prefixes: [`/${first}`] }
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
