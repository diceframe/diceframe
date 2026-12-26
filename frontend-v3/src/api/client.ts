import { i18n } from '@/lib/i18n'
import { ApiError, parseErrorData } from './apiError'
import {
  activeGuestRelaySession, buildGuestRelayEventsUrl, buildGuestRelayProxyUrl,
  guestRelayStorageScope, isGuestRelayActiveForGame,
} from '@/features/peer/guestSession'
import { activePeerGameClient } from '@/peer/game/bridge'
import { getStoredPlayerPassport } from '@/utils/localCardVault'
import {
  applyMutationInvalidationScope,
  cacheTtlForPath,
  defaultGetTimeoutMs,
  extractFilename,
  extractGameKeyFromPath,
  getCacheEpoch,
  getInFlight,
  getResponseCache,
  invalidateApiCache,
  isDelegateRequest,
  isPeekOnlyCachePath,
  mutationInvalidationScope,
  setActiveGetDelta,
  subscribeActiveGets,
  type ApiRequestInit,
} from './requestCache'

export { extractFilename, invalidateApiCache, subscribeActiveGets, type ApiRequestInit }
export { ApiError, errorMessage } from './apiError'

const ACCESS_TOKEN_KEY = 'trpg_access_token'
const CURRENT_GAME_KEY = 'trpg_current_game'
const BACKEND_URL_KEY = 'trpg_backend_url'
const HTTP_SCHEME_RE = /^https?:\/\//i

export const SEAT_TOKEN_HEADER = 'X-Seat-Token'
export const ROOM_TOKEN_HEADER = 'X-Room-Token'
export const PASSPORT_HEADER = 'X-Player-Passport'
export const ROOM_TOKEN_REJECTED_EVENT = 'trpg:room-token-rejected'

export async function retryOnRateLimit<T>(request: () => Promise<T>, maxWaitSeconds = 10): Promise<T> {
  try {
    return await request()
  } catch (error: unknown) {
    const wait = error instanceof ApiError && error.status === 429 ? Number(error.retryAfter || 0) : 0
    if (!wait || wait > maxWaitSeconds) throw error
    await new Promise(resolve => setTimeout(resolve, wait * 1000))
    return await request()
  }
}

export function isStandaloneFrontend(): boolean {
  return typeof (globalThis as Record<string, unknown>).__DF_STANDALONE__ !== 'undefined'
    && Boolean((globalThis as Record<string, unknown>).__DF_STANDALONE__)
}

export function normalizeBackendUrl(value: string): string {
  let raw = String(value || '').trim()
  if (!raw) return ''
  if (!HTTP_SCHEME_RE.test(raw)) raw = `http://${raw}`
  try {
    const parsed = new URL(raw)
    if (!['http:', 'https:'].includes(parsed.protocol)) return ''
    if (parsed.username || parsed.password || parsed.search || parsed.hash) return ''
    return `${parsed.origin}${parsed.pathname.replace(/\/+$/, '')}`
  } catch {
    return ''
  }
}

function hashQueryParams(): URLSearchParams {
  if (typeof location === 'undefined') return new URLSearchParams()
  return new URLSearchParams(location.hash.split('?')[1] || '')
}

export function backendUrlFromShareLink(): string {
  const fromHash = normalizeBackendUrl(hashQueryParams().get('server') || '')
  if (fromHash) return fromHash
  if (typeof location === 'undefined') return ''
  return normalizeBackendUrl(new URLSearchParams(location.search || '').get('server') || '')
}

export function currentBackendUrl(): string {
  if (!isStandaloneFrontend()) return ''
  const fromShare = backendUrlFromShareLink()
  if (fromShare) {
    try { localStorage.setItem(BACKEND_URL_KEY, fromShare) } catch { /* ignore */ }
    return fromShare
  }
  try {
    return normalizeBackendUrl(localStorage.getItem(BACKEND_URL_KEY) || '')
  } catch {
    return ''
  }
}

export function setBackendUrl(value: string): string {
  const normalized = normalizeBackendUrl(value)
  if (!normalized) throw new Error('invalid-backend-url')
  localStorage.setItem(BACKEND_URL_KEY, normalized)
  invalidateOwnerAccessCache()
  invalidateApiCache()
  return normalized
}

export function buildApiUrl(path: string): string {
  const relayUrl = buildGuestRelayProxyUrl(path)
  if (relayUrl) return relayUrl
  const route = path.startsWith('/api') ? path : `/api${path.startsWith('/') ? path : `/${path}`}`
  const backend = currentBackendUrl()
  return backend ? `${backend}${route}` : route
}

function accessTokenStorageKey(): string {
  const backend = currentBackendUrl()
  return backend ? `${ACCESS_TOKEN_KEY}:${encodeURIComponent(backend)}` : ACCESS_TOKEN_KEY
}

export function getAccessToken(): string {
  try {
    return localStorage.getItem(accessTokenStorageKey()) || ''
  } catch {
    return ''
  }
}

export function hasAccessToken(): boolean {
  return Boolean(getAccessToken())
}

let ownerCheckCache: { status: 'allowed' | 'login-required' | 'unavailable'; at: number } | null = null
let lastRequestLocale = ''

function syncCacheLocale(): void {
  const current = String(i18n.global.locale.value || 'zh-CN')
  // Cached GET responses can embed localized content (/rules, /world-templates,
  // /adventures, ...), so a UI-language switch invalidates the whole short-lived
  // response cache instead of only one path.
  if (lastRequestLocale && lastRequestLocale !== current) invalidateApiCache()
  lastRequestLocale = current
}

export function peekApiCache<T = unknown>(path: string, allowStale = true): T | undefined {
  syncCacheLocale()
  const hit = getResponseCache.get(buildApiUrl(path))
  if (!hit || (!allowStale && hit.expiresAt <= Date.now())) return undefined
  return hit.value as T
}

export function invalidateOwnerAccessCache(): void {
  ownerCheckCache = null
}

export function setAccessToken(token: string): void {
  invalidateOwnerAccessCache()
  invalidateApiCache()
  try {
    const key = accessTokenStorageKey()
    if (token) localStorage.setItem(key, token)
    else localStorage.removeItem(key)
  } catch { /* ignore */ }
}

export function clearAccessToken(): void {
  setAccessToken('')
}

export function roomTokenKey(gameKey: string): string {
  const scope = guestRelayStorageScope() || currentBackendUrl()
  const base = `trpg_room_token_${gameKey}`
  return scope ? `${base}@${encodeURIComponent(scope)}` : base
}

export function getRoomToken(gameKey: string): string {
  if (!gameKey) return ''
  try { return localStorage.getItem(roomTokenKey(gameKey)) || '' } catch { return '' }
}

export function storeRoomToken(gameKey: string, token: string): void {
  if (!gameKey) return
  try {
    if (token) localStorage.setItem(roomTokenKey(gameKey), token)
    else localStorage.removeItem(roomTokenKey(gameKey))
  } catch { /* ignore */ }
}

export function clearRoomToken(gameKey: string): void { storeRoomToken(gameKey, '') }

export function seatTokenKey(gameKey: string): string {
  const scope = guestRelayStorageScope() || currentBackendUrl()
  const base = `trpg_seat_token_${gameKey}`
  return scope ? `${base}@${encodeURIComponent(scope)}` : base
}

export function getSeatToken(gameKey: string): string {
  if (!gameKey) return ''
  try { return localStorage.getItem(seatTokenKey(gameKey)) || '' } catch { return '' }
}

export function storeSeatToken(gameKey: string, token: string): void {
  if (!gameKey) return
  try {
    if (token) localStorage.setItem(seatTokenKey(gameKey), token)
    else localStorage.removeItem(seatTokenKey(gameKey))
  } catch { /* ignore */ }
}

export function clearSeatToken(gameKey: string): void {
  storeSeatToken(gameKey, '')
}

export function getCurrentGameKey(): string {
  try {
    return localStorage.getItem(CURRENT_GAME_KEY) || ''
  } catch {
    return ''
  }
}

export function setCurrentGameKey(gameKey: string): void {
  try {
    if (gameKey) localStorage.setItem(CURRENT_GAME_KEY, gameKey)
    else localStorage.removeItem(CURRENT_GAME_KEY)
  } catch { /* ignore */ }
}

export function isPlayerShareLocation(): boolean {
  if (typeof location === 'undefined') return false
  if (location.hash.startsWith('#/join')) return true
  const q = hashQueryParams()
  const gk = q.get('game') || ''
  if (gk && isGuestRelayActiveForGame(gk)) return true
  const share = q.get('share')
  if (q.has('user') || share === '1' || share === 'true' || share === 'yes') return true
  if ((location.hash.startsWith('#/play') || location.hash.startsWith('#/map')) && !hasAccessToken()) {
    if (gk && (getSeatToken(gk) || getRoomToken(gk))) return true
  }
  return false
}

export function authHeaders(init?: HeadersInit, json = true, method?: string, path = ''): Headers {
  const headers = new Headers(init)
  if (json && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const token = getAccessToken()
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  } else if (!token && !headers.has(PASSPORT_HEADER)) {
    const passport = getStoredPlayerPassport()
    if (passport?.token) headers.set(PASSPORT_HEADER, passport.token)
  }
  const gk = extractGameKeyFromPath(path)
  if (gk) {
    const rt = getRoomToken(gk)
    if (rt && !headers.has(ROOM_TOKEN_HEADER)) headers.set(ROOM_TOKEN_HEADER, rt)
    // Only attach X-Seat-Token on player share/join pages (never pollute owner or delegate requests).
    if (isPlayerShareLocation() && !isDelegateRequest(path)) {
      const st = getSeatToken(gk)
      if (st && !headers.has(SEAT_TOKEN_HEADER)) headers.set(SEAT_TOKEN_HEADER, st)
    }
  }
  if (!headers.has('Accept-Language')) headers.set('Accept-Language', String(i18n.global.locale.value || 'zh-CN'))
  if (method && method.toUpperCase() !== 'GET') headers.set('X-TRPG-Confirm', 'true')
  return headers
}

function handleRejectedSeatToken(path: string, status: number, code?: string): boolean {
  if (status !== 401 || code !== 'SEAT_TOKEN_INVALID') return false
  const gk = extractGameKeyFromPath(path)
  if (!gk) return true
  clearSeatToken(gk)
  if (hasAccessToken() && !isGuestRelayActiveForGame(gk)) return true
  try { localStorage.removeItem(`trpg_play_user_${gk}`) } catch { /* ignore */ }
  if (typeof location !== 'undefined' && !location.hash.startsWith('#/join')) {
    const params = new URLSearchParams({ game: gk, share: '1', notice: 'seat' })
    location.hash = `/join?${params.toString()}`
  }
  return true
}

function handleRejectedRoomToken(path: string, status: number, data: unknown): boolean {
  const gk = extractGameKeyFromPath(path)
  const inGuestRelay = Boolean(gk && isGuestRelayActiveForGame(gk))
  if (status !== 403 || (hasAccessToken() && !inGuestRelay) || !isPlayerShareLocation()) return false
  const payload = data && typeof data === 'object' ? (data as Record<string, unknown>) : {}
  if (payload.needs_room_password !== true) return false
  if (!gk) return true
  clearRoomToken(gk)
  if (typeof window !== 'undefined' && typeof location !== 'undefined') {
    if (location.hash.startsWith('#/join')) {
      window.dispatchEvent(new CustomEvent(ROOM_TOKEN_REJECTED_EVENT, { detail: { gameKey: gk } }))
      return true
    }
    const params = new URLSearchParams({ game: gk, share: '1', notice: 'room' })
    location.hash = `/join?${params.toString()}`
  }
  return true
}

function handleUnauthorized(url: string, path: string, code?: string): void {
  if (code === 'SEAT_TOKEN_INVALID') return
  if (
    url.includes('/api/config')
    || url.includes('/api/login')
    || url.includes('/api/pairing/claim')
    || url.includes('/api/player-passports/')
    || path.includes('/player-passports/')
    || isPlayerShareLocation()
  ) {
    return
  }
  clearAccessToken()
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('df:auth-expired'))
  }
}

function withShareLocationQuery(url: string, path: string): string {
  const gk = extractGameKeyFromPath(path)
  if (!gk || !isPlayerShareLocation()) return url
  const hq = hashQueryParams()
  const extra = new URLSearchParams()
  const hasParam = (k: string) => new RegExp(`[?&]${k}=`).test(url)
  if (!hasParam('share')) extra.set('share', hq.get('share') || '1')
  if (hq.has('delegate') && !hasParam('delegate')) extra.set('delegate', hq.get('delegate')!)
  const sendUser = (hasAccessToken() && !isGuestRelayActiveForGame(gk)) || !getSeatToken(gk)
  if (sendUser && hq.has('user') && !hasParam('user')) extra.set('user', hq.get('user')!)
  const qs = extra.toString()
  return qs ? `${url}${url.includes('?') ? '&' : '?'}${qs}` : url
}

export async function api<T = unknown>(path: string, init: ApiRequestInit = {}): Promise<T> {
  syncCacheLocale()
  const peerClient = activePeerGameClient()
  if (peerClient && peerClient.handlesGamePath(path)) {
    const peerResult = await peerClient.tryApi<T>(path, init)
    if (peerResult.handled) return peerResult.value as T
  }
  const url = withShareLocationQuery(buildApiUrl(path), path)
  const isRaw = init.body instanceof FormData || init.body instanceof Blob
  const method = (init.method || 'GET').toUpperCase()
  const cacheTtl = method === 'GET' && !init.signal ? cacheTtlForPath(path) : 0
  const peekOnly = method === 'GET' && !init.signal && cacheTtl === 0 && isPeekOnlyCachePath(path)
  const cacheKey = cacheTtl > 0 ? url : ''

  if (method !== 'GET') {
    applyMutationInvalidationScope(mutationInvalidationScope(path))
  } else if (cacheKey) {
    const hit = getResponseCache.get(cacheKey)
    if (hit && hit.expiresAt > Date.now()) {
      return hit.value as T
    }
    const existing = getInFlight.get(cacheKey)
    if (existing) return (await existing) as T
  }

  const reqEpoch = getCacheEpoch()
  const timeoutMs = init.timeoutMs ?? (method === 'GET' ? defaultGetTimeoutMs(path) : 0)

  const runFetch = async (): Promise<T> => {
    const controller = timeoutMs > 0 && typeof AbortController !== 'undefined' ? new AbortController() : null
    let timedOut = false
    let timer: ReturnType<typeof setTimeout> | null = null
    const externalSignal = init.signal
    const onExternalAbort = () => controller?.abort()
    if (controller) {
      if (externalSignal?.aborted) controller.abort()
      else externalSignal?.addEventListener('abort', onExternalAbort, { once: true })
      timer = setTimeout(() => {
        timedOut = true
        controller.abort()
      }, timeoutMs)
    }
    if (method === 'GET') setActiveGetDelta(1)
    try {
      const { timeoutMs: _ignoredTimeout, ...fetchInit } = init
      void _ignoredTimeout
      const res = await fetch(url, {
        ...fetchInit,
        signal: controller ? controller.signal : externalSignal,
        credentials: 'include',
        headers: authHeaders(init.headers, !isRaw && init.body !== undefined, method, path),
      })
      if (!res.ok) {
        const data = await res.json().catch(() => ({}))
        const err = parseErrorData(res.status, data)
        const seatHandled = handleRejectedSeatToken(path, res.status, err.code)
        handleRejectedRoomToken(path, res.status, data)
        if (res.status === 401 && !seatHandled) handleUnauthorized(url, path, err.code)
        throw err
      }
      if (res.status === 204) return {} as T
      const json = (await res.json()) as T
      if (reqEpoch === getCacheEpoch()) {
        if (cacheKey) getResponseCache.set(cacheKey, { value: json, expiresAt: Date.now() + cacheTtl })
        else if (peekOnly) getResponseCache.set(url, { value: json, expiresAt: 0 })
      }
      return json
    } catch (err) {
      if (timedOut) {
        throw new ApiError(String(i18n.global.t('requestTimeout')), 408, 'REQUEST_TIMEOUT')
      }
      throw err
    } finally {
      if (timer) clearTimeout(timer)
      if (controller && externalSignal) externalSignal.removeEventListener('abort', onExternalAbort)
      if (method === 'GET') setActiveGetDelta(-1)
    }
  }

  if (!cacheKey) return runFetch()
  const promise: Promise<T> = runFetch().finally(() => {
    // Only clear the entry this promise owns; an invalidation may have already
    // replaced it with a newer in-flight request for the same cache key.
    if (getInFlight.get(cacheKey) === promise) getInFlight.delete(cacheKey)
  })
  getInFlight.set(cacheKey, promise)
  return promise
}

export async function apiBlob(path: string, init: RequestInit = {}): Promise<Response> {
  const peerClient = activePeerGameClient()
  if (peerClient && peerClient.handlesGamePath(path) && (init.method || 'GET').toUpperCase() === 'GET') {
    const blob = await peerClient.tryAssetBlob(path)
    if (blob) {
      return new Response(blob, {
        status: 200,
        headers: { 'Content-Type': blob.type || 'application/octet-stream' },
      })
    }
  }
  const url = withShareLocationQuery(buildApiUrl(path), path)
  const isRaw = init.body instanceof FormData || init.body instanceof Blob
  const method = init.method || 'GET'
  const res = await fetch(url, {
    ...init,
    credentials: 'include',
    headers: authHeaders(init.headers, !isRaw && init.body !== undefined, method, path),
  })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    const err = parseErrorData(res.status, data)
    const seatHandled = handleRejectedSeatToken(path, res.status, err.code)
    handleRejectedRoomToken(path, res.status, data)
    if (res.status === 401 && !seatHandled) handleUnauthorized(url, path, err.code)
    throw err
  }
  return res
}

export async function validateAccessToken(password: string): Promise<void> {
  const headers = new Headers()
  if (password) headers.set('Authorization', `Bearer ${password}`)
  const res = await fetch(buildApiUrl('/login'), {
    method: 'POST',
    headers,
    credentials: 'include',
  })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw parseErrorData(res.status, data)
  }
}

export async function checkOwnerAccess(force = false): Promise<'allowed' | 'login-required' | 'unavailable'> {
  if (!force && ownerCheckCache && ownerCheckCache.status === 'allowed' && Date.now() - ownerCheckCache.at < 60_000) {
    return ownerCheckCache.status
  }
  try {
    const res = await fetch(buildApiUrl('/me'), {
      headers: authHeaders(undefined, false, 'GET'),
      credentials: 'include',
    })
    const status = res.status === 401 ? 'login-required' : (res.ok ? 'allowed' : 'unavailable')
    ownerCheckCache = { status, at: Date.now() }
    return status
  } catch {
    return 'unavailable'
  }
}

export async function openGameEventSource(gameKey: string): Promise<EventSource> {
  const { ticket } = await api<{ ticket: string }>(`/games/${encodeURIComponent(gameKey)}/sse-ticket`, { method: 'POST' })
  const relayUrl = activeGuestRelaySession()?.gameKey === gameKey
    ? buildGuestRelayEventsUrl(ticket)
    : null
  if (relayUrl) {
    return new EventSource(relayUrl, { withCredentials: true })
  }
  return new EventSource(buildApiUrl(`/games/${encodeURIComponent(gameKey)}/sse?ticket=${encodeURIComponent(ticket)}`), {
    withCredentials: true,
  })
}
