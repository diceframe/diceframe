import { i18n } from '@/lib/i18n'
import { activePeerGameClient } from '@/peer/game/bridge'

const ACCESS_TOKEN_KEY = 'trpg_access_token'
const CURRENT_GAME_KEY = 'trpg_current_game'
const BACKEND_URL_KEY = 'trpg_backend_url'
const HTTP_SCHEME_RE = /^https?:\/\//i

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
  ) {
    super(message)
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

export function currentBackendUrl(): string {
  if (!isStandaloneFrontend()) return ''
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
  return normalized
}

export function buildApiUrl(path: string): string {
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

export function invalidateOwnerAccessCache(): void {
  ownerCheckCache = null
}

export function setAccessToken(token: string): void {
  invalidateOwnerAccessCache()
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
  return `trpg_room_token_${gameKey}`
}

export function getRoomToken(gameKey: string): string {
  try {
    return localStorage.getItem(roomTokenKey(gameKey)) || ''
  } catch {
    return ''
  }
}

export function storeRoomToken(gameKey: string, token: string): void {
  try {
    if (token) localStorage.setItem(roomTokenKey(gameKey), token)
    else localStorage.removeItem(roomTokenKey(gameKey))
  } catch { /* ignore */ }
}

export function seatTokenKey(gameKey: string): string {
  return `trpg_seat_token_${gameKey}`
}

export function getSeatToken(gameKey: string): string {
  try {
    return localStorage.getItem(seatTokenKey(gameKey)) || ''
  } catch {
    return ''
  }
}

export function storeSeatToken(gameKey: string, token: string): void {
  try {
    if (token) localStorage.setItem(seatTokenKey(gameKey), token)
    else localStorage.removeItem(seatTokenKey(gameKey))
  } catch { /* ignore */ }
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

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError && err.code) {
    const localized = i18n.global.t(`apiErrors.${err.code}`)
    if (localized && localized !== `apiErrors.${err.code}`) return String(localized)
  }
  if (err instanceof Error && err.message) return err.message
  if (typeof err === 'string' && err) return err
  return String(i18n.global.t('requestFailed'))
}

function extractGameKeyFromPath(path: string): string {
  const m = path.match(/\/games\/([^/?#]+)/)
  if (!m) return ''
  try {
    return decodeURIComponent(m[1] || '')
  } catch {
    return m[1] || ''
  }
}

export function authHeaders(init?: HeadersInit, json = true, method?: string, path = ''): Headers {
  const headers = new Headers(init)
  if (json && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const token = getAccessToken()
  if (token && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`)
  const gk = extractGameKeyFromPath(path)
  if (gk) {
    const rt = getRoomToken(gk)
    if (rt && !headers.has('X-Room-Token')) headers.set('X-Room-Token', rt)
    const st = getSeatToken(gk)
    if (st && !headers.has('X-Seat-Token')) headers.set('X-Seat-Token', st)
  }
  if (!headers.has('Accept-Language')) headers.set('Accept-Language', String(i18n.global.locale.value || 'zh-CN'))
  if (method && method.toUpperCase() !== 'GET') headers.set('X-TRPG-Confirm', 'true')
  return headers
}

async function parseError(res: Response): Promise<ApiError> {
  let msg = `HTTP ${res.status}`
  let code: string | undefined
  try {
    const data = await res.json()
    if (data && typeof data === 'object') {
      const d = data as Record<string, unknown>
      msg = String(d.error || d.detail || d.message || msg)
      if (typeof d.error_code === 'string') code = d.error_code
      else if (typeof d.code === 'string') code = d.code
    }
  } catch { /* ignore */ }
  return new ApiError(msg, res.status, code)
}

function handleUnauthorized(url: string): void {
  if (url.includes('/api/config') || url.includes('/api/login') || url.includes('/api/pairing/claim')) return
  clearAccessToken()
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('df:auth-expired'))
  }
}

export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const peerClient = activePeerGameClient()
  if (peerClient && peerClient.handlesGamePath(path)) {
    const peerResult = await peerClient.tryApi<T>(path, init)
    if (peerResult.handled) return peerResult.value as T
  }
  const url = buildApiUrl(path)
  const isRaw = init.body instanceof FormData || init.body instanceof Blob
  const method = init.method || 'GET'
  const res = await fetch(url, {
    ...init,
    credentials: 'include',
    headers: authHeaders(init.headers, !isRaw && init.body !== undefined, method, path),
  })
  if (res.status === 401) handleUnauthorized(url)
  if (!res.ok) throw await parseError(res)
  if (res.status === 204) return {} as T
  return (await res.json()) as T
}

export async function apiBlob(path: string, init: RequestInit = {}): Promise<Response> {
  const url = buildApiUrl(path)
  const isRaw = init.body instanceof FormData || init.body instanceof Blob
  const method = init.method || 'GET'
  const res = await fetch(url, {
    ...init,
    credentials: 'include',
    headers: authHeaders(init.headers, !isRaw && init.body !== undefined, method, path),
  })
  if (res.status === 401) handleUnauthorized(url)
  if (!res.ok) throw await parseError(res)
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
  if (!res.ok) throw await parseError(res)
}

export async function checkOwnerAccess(force = false): Promise<'allowed' | 'login-required' | 'unavailable'> {
  if (!force && ownerCheckCache && ownerCheckCache.status === 'allowed' && Date.now() - ownerCheckCache.at < 8000) {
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
  return new EventSource(buildApiUrl(`/games/${encodeURIComponent(gameKey)}/sse?ticket=${encodeURIComponent(ticket)}`), {
    withCredentials: true,
  })
}

export function extractFilename(res: Response, fallback: string): string {
  const cd = res.headers.get('Content-Disposition') || ''
  const utf = cd.match(/filename\*=UTF-8''([^;\n]+)/i)
  if (utf?.[1]) {
    try {
      return decodeURIComponent(utf[1].trim())
    } catch { /* ignore */ }
  }
  const plain = cd.match(/filename="?([^";\n]+)"?/i)
  if (plain?.[1]) return plain[1].trim()
  return fallback
}
