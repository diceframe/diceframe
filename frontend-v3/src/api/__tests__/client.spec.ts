import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  PASSPORT_HEADER,
  ROOM_TOKEN_HEADER,
  ROOM_TOKEN_REJECTED_EVENT,
  SEAT_TOKEN_HEADER,
  api,
  authHeaders,
  buildApiUrl,
  clearAccessToken,
  clearRoomToken,
  clearSeatToken,
  currentBackendUrl,
  errorMessage,
  getAccessToken,
  getRoomToken,
  getSeatToken,
  invalidateApiCache,
  normalizeBackendUrl,
  peekApiCache,
  setAccessToken,
  storeRoomToken,
  storeSeatToken,
} from '../client'
import { setStoredPlayerPassport } from '@/utils/localCardVault'
import { i18n } from '@/lib/i18n'
import { getInFlight } from '../requestCache'

describe('api/client utilities & auth boundaries', () => {
  beforeEach(() => {
    localStorage.clear()
    location.hash = '#/overview'
    delete (globalThis as Record<string, unknown>).__DF_STANDALONE__
  })

  afterEach(() => {
    vi.restoreAllMocks()
    delete (globalThis as Record<string, unknown>).__DF_STANDALONE__
  })

  it('normalizes valid backend URLs and rejects invalid ones', () => {
    expect(normalizeBackendUrl('127.0.0.1:18000/')).toBe('http://127.0.0.1:18000')
    expect(normalizeBackendUrl('https://play.diceframe.app///')).toBe('https://play.diceframe.app')
    expect(normalizeBackendUrl('javascript:alert(1)')).toBe('')
    expect(normalizeBackendUrl('https://user:pass@example.com')).toBe('')
    expect(normalizeBackendUrl('')).toBe('')
  })

  it('parses ?server= in standalone mode and scopes token storage per backend', () => {
    ;(globalThis as Record<string, unknown>).__DF_STANDALONE__ = true
    location.hash = '#/join?game=g1&share=1&server=https%3A%2F%2Fhost-a.example.com'
    expect(currentBackendUrl()).toBe('https://host-a.example.com')
    expect(buildApiUrl('/games/g1')).toBe('https://host-a.example.com/api/games/g1')

    storeSeatToken('g1', 'seat-a')
    expect(getSeatToken('g1')).toBe('seat-a')

    location.hash = '#/join?game=g1&share=1&server=https%3A%2F%2Fhost-b.example.com'
    expect(currentBackendUrl()).toBe('https://host-b.example.com')
    expect(getSeatToken('g1')).toBe('')
  })

  it('builds /api-prefixed paths cleanly', () => {
    expect(buildApiUrl('/games')).toBe('/api/games')
    expect(buildApiUrl('games/demo')).toBe('/api/games/demo')
    expect(buildApiUrl('/api/config')).toBe('/api/config')
  })

  it('only attaches X-Seat-Token on player share locations and never on owner or delegate requests', () => {
    setAccessToken('owner-secret')
    storeSeatToken('g1', 'seat-secret')
    storeRoomToken('g1', 'room-secret')

    // Owner page: Authorization + X-Room-Token, NEVER X-Seat-Token
    location.hash = '#/play?game=g1'
    const ownerHeaders = authHeaders(undefined, false, 'GET', '/games/g1')
    expect(ownerHeaders.get('Authorization')).toBe('Bearer owner-secret')
    expect(ownerHeaders.get(ROOM_TOKEN_HEADER)).toBe('room-secret')
    expect(ownerHeaders.get(SEAT_TOKEN_HEADER)).toBeNull()

    // Player share page: X-Seat-Token IS attached
    location.hash = '#/play?game=g1&share=1'
    const shareHeaders = authHeaders(undefined, false, 'GET', '/games/g1')
    expect(shareHeaders.get(SEAT_TOKEN_HEADER)).toBe('seat-secret')

    // Delegate path: X-Seat-Token is NEVER attached
    const delegateHeaders = authHeaders(undefined, false, 'POST', '/games/g1/action?delegate=1')
    expect(delegateHeaders.get(SEAT_TOKEN_HEADER)).toBeNull()
  })

  it('attaches X-Player-Passport only when no owner access token is set', () => {
    setStoredPlayerPassport({ token: 'dfp_1234567890abcdef1234', scope: 'passport:abc', passport_id: 'abc', label: 'P1' })

    const guestHeaders = authHeaders(undefined, false, 'GET', '/games/g1/character-cards')
    expect(guestHeaders.get(PASSPORT_HEADER)).toBe('dfp_1234567890abcdef1234')
    expect(guestHeaders.get('Authorization')).toBeNull()

    setAccessToken('owner-secret')
    const ownerHeaders = authHeaders(undefined, false, 'GET', '/character-cards')
    expect(ownerHeaders.get('Authorization')).toBe('Bearer owner-secret')
    expect(ownerHeaders.get(PASSPORT_HEADER)).toBeNull()
  })

  it('handles 401 SEAT_TOKEN_INVALID by clearing seat token without wiping owner token', async () => {
    setAccessToken('owner-secret')
    storeSeatToken('g1', 'stale-seat')
    location.hash = '#/play?game=g1&share=1'

    const expiredListener = vi.fn()
    window.addEventListener('df:auth-expired', expiredListener)
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ error: 'Invalid seat token', error_code: 'SEAT_TOKEN_INVALID' }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      }),
    )

    await expect(api('/games/g1')).rejects.toMatchObject({ status: 401, code: 'SEAT_TOKEN_INVALID' })
    expect(getSeatToken('g1')).toBe('')
    expect(getAccessToken()).toBe('owner-secret')
    expect(expiredListener).not.toHaveBeenCalled()
    window.removeEventListener('df:auth-expired', expiredListener)
  })

  it('handles 403 needs_room_password by clearing room token and dispatching event without wiping owner token', async () => {
    clearAccessToken()
    storeRoomToken('g1', 'expired-room')
    location.hash = '#/join?game=g1&share=1'

    const rejectedEvents: string[] = []
    const onRejected = (event: Event) => {
      const gk = (event as CustomEvent<{ gameKey?: string }>).detail?.gameKey
      if (gk) rejectedEvents.push(gk)
    }
    window.addEventListener(ROOM_TOKEN_REJECTED_EVENT, onRejected)

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ error: 'Password required', needs_room_password: true }), {
        status: 403,
        headers: { 'Content-Type': 'application/json' },
      }),
    )

    await expect(api('/games/g1/characters')).rejects.toMatchObject({ status: 403 })
    expect(getRoomToken('g1')).toBe('')
    expect(rejectedEvents).toEqual(['g1'])
    window.removeEventListener(ROOM_TOKEN_REJECTED_EVENT, onRejected)
  })

  it('exempts /player-passports/me 401 from wiping owner token', async () => {
    setAccessToken('owner-secret')
    const expiredListener = vi.fn()
    window.addEventListener('df:auth-expired', expiredListener)

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ ok: false, error: 'Invalid passport', error_code: 'invalid_passport' }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      }),
    )

    await expect(api('/player-passports/me', { headers: { [PASSPORT_HEADER]: 'dfp_bad' } })).rejects.toMatchObject({
      status: 401,
      code: 'invalid_passport',
    })
    expect(getAccessToken()).toBe('owner-secret')
    expect(expiredListener).not.toHaveBeenCalled()
    window.removeEventListener('df:auth-expired', expiredListener)
  })

  it('clears tokens and extracts friendly errorMessage', () => {
    storeRoomToken('g1', 'room-tok')
    clearRoomToken('g1')
    expect(getRoomToken('g1')).toBe('')
    storeSeatToken('g1', 'seat-tok')
    clearSeatToken('g1')
    expect(getSeatToken('g1')).toBe('')

    expect(errorMessage(new ApiError('Bad Request', 400))).toBe('Bad Request')
    expect(errorMessage(new Error('Boom'))).toBe('Boom')
    expect(errorMessage('raw string')).toBe('raw string')
  })

  it('extracts a readable message when the API error field is an object', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ error: { message: 'Model unavailable', code: 'model_error' } }), {
        status: 400,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    await expect(api('/games/g1/story-recap', { method: 'POST', body: '{}' })).rejects.toMatchObject({
      message: 'Model unavailable',
    })
  })

  it('populates synchronous peekApiCache for cached GET routes and aborts with REQUEST_TIMEOUT when timeoutMs elapses', async () => {
    invalidateApiCache()
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ games: [{ game_key: 'g1' }] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    expect(peekApiCache('/games')).toBeUndefined()
    await api('/games')
    expect(peekApiCache<{ games: Array<{ game_key: string }> }>('/games')?.games[0]?.game_key).toBe('g1')

    vi.spyOn(globalThis, 'fetch').mockImplementationOnce((_url, init) => new Promise((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    }))
    await expect(api('/games/slow-check', { timeoutMs: 25 })).rejects.toMatchObject({
      status: 408,
      code: 'REQUEST_TIMEOUT',
    })
  })

  it('appends share=1 to /games requests on #/join so invited guests without owner password can load and join', async () => {
    location.hash = '#/join?game=g1&share=1'
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ game_key: 'g1' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    await api('/games/g1')
    expect(String(fetchSpy.mock.calls[0]?.[0] || '')).toContain('/api/games/g1?share=1')
  })

  it('never short-circuits live GET /games/{key} with TTL cache while still updating peekApiCache and preventing stale epoch writes', async () => {
    invalidateApiCache()
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(JSON.stringify({ game_key: 'g1', round_number: 1 }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ game_key: 'g1', round_number: 2 }), { status: 200, headers: { 'Content-Type': 'application/json' } }))

    const first = await api<{ round_number: number }>('/games/g1')
    expect(first.round_number).toBe(1)
    expect(peekApiCache<{ round_number: number }>('/games/g1')?.round_number).toBe(1)

    const second = await api<{ round_number: number }>('/games/g1')
    expect(second.round_number).toBe(2)
    expect(fetchSpy).toHaveBeenCalledTimes(2)

    // Cache epoch guard: in-flight GET started before invalidation must not overwrite cache on resolve
    let resolveStale!: (r: Response) => void
    fetchSpy.mockImplementationOnce(() => new Promise(res => { resolveStale = res }))
    const inFlight = api<{ games: unknown[] }>('/games')
    invalidateApiCache()
    resolveStale(new Response(JSON.stringify({ games: [{ game_key: 'stale' }] }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    await inFlight
    expect(peekApiCache('/games')).toBeUndefined()
  })

  it('treats seat-token guest on #/play or #/map without ?share=1 as a player share location', () => {
    clearAccessToken()
    storeSeatToken('g1', 'seat-only-tok')
    location.hash = '#/map?game=g1'
    const headers = authHeaders(undefined, false, 'GET', '/games/g1/map')
    expect(headers.get(SEAT_TOKEN_HEADER)).toBe('seat-only-tok')
  })

  it('does not clear business GET caches for infrastructure POSTs like sse-ticket', async () => {
    invalidateApiCache()
    const jsonResponse = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ game_key: 'g1', round_number: 1 }))
      .mockResolvedValueOnce(jsonResponse({ rules: [{ rule_id: 'dnd5e' }] }))
      .mockResolvedValueOnce(jsonResponse({ ticket: 'sse-ticket-1' }))

    await api('/games/g1')
    await api('/rules')
    expect(peekApiCache<{ game_key: string }>('/games/g1')?.game_key).toBe('g1')
    expect(peekApiCache<{ rules: unknown[] }>('/rules')?.rules).toHaveLength(1)

    await api('/games/g1/sse-ticket', { method: 'POST' })
    expect(fetchSpy).toHaveBeenCalledTimes(3)
    expect(peekApiCache<{ game_key: string }>('/games/g1')?.game_key).toBe('g1')
    expect(peekApiCache<{ rules: unknown[] }>('/rules')?.rules).toHaveLength(1)
  })

  it('invalidates cached GETs by resource prefix instead of clearing every cache', async () => {
    invalidateApiCache()
    const jsonResponse = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ game_key: 'g1', round_number: 1 }))
      .mockResolvedValueOnce(jsonResponse({ rules: [{ rule_id: 'dnd5e' }] }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))

    await api('/games/g1')
    await api('/rules')
    expect(peekApiCache('/games/g1')).toBeDefined()
    expect(peekApiCache('/rules')).toBeDefined()

    await api('/games/g1/intents', { method: 'POST', body: '{}' })
    expect(peekApiCache('/games/g1')).toBeUndefined()
    expect(peekApiCache('/rules')).toBeDefined()
  })

  it('matches cache invalidation prefixes only at path segment boundaries', async () => {
    invalidateApiCache()
    const jsonResponse = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ game_key: 'g1' }))
      .mockResolvedValueOnce(jsonResponse({ game_key: 'g10' }))

    await api('/games/g1')
    await api('/games/g10')
    expect(peekApiCache('/games/g1')).toBeDefined()
    expect(peekApiCache('/games/g10')).toBeDefined()

    invalidateApiCache('/games/g1')
    expect(peekApiCache('/games/g1')).toBeUndefined()
    expect(peekApiCache('/games/g10')).toBeDefined()
  })

  it('invalidates all content caches for content import and review commits', async () => {
    invalidateApiCache()
    const jsonResponse = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ rules: [] }))
      .mockResolvedValueOnce(jsonResponse({ books: [] }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))
      .mockResolvedValueOnce(jsonResponse({ worlds: [] }))
      .mockResolvedValueOnce(jsonResponse({ modules: [] }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))

    await api('/rules')
    await api('/lorebooks')
    expect(peekApiCache('/rules')).toBeDefined()
    expect(peekApiCache('/lorebooks')).toBeDefined()

    await api('/content/import/commit', { method: 'POST', body: '{}' })
    expect(peekApiCache('/rules')).toBeUndefined()
    expect(peekApiCache('/lorebooks')).toBeUndefined()

    await api('/worlds')
    await api('/modules')
    expect(peekApiCache('/worlds')).toBeDefined()
    expect(peekApiCache('/modules')).toBeDefined()

    await api('/content-review/commit', { method: 'POST', body: '{}' })
    expect(peekApiCache('/worlds')).toBeUndefined()
    expect(peekApiCache('/modules')).toBeUndefined()
  })

  it('does not invalidate caches for read-only content previews and reviews', async () => {
    invalidateApiCache()
    const jsonResponse = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ rules: [] }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))

    await api('/rules')
    expect(peekApiCache('/rules')).toBeDefined()

    await api('/content-review/preview', { method: 'POST', body: '{}' })
    await api('/content-review/review', { method: 'POST', body: '{}' })
    await api('/content/import/preview', { method: 'POST', body: '{}' })
    expect(peekApiCache('/rules')).toBeDefined()
  })

  it('invalidates scoped game and plugin content caches without cross-game collisions', async () => {
    invalidateApiCache()
    const jsonResponse = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ games: [] }))
      .mockResolvedValueOnce(jsonResponse({ game_key: 'g1' }))
      .mockResolvedValueOnce(jsonResponse({ game_key: 'g10' }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))
      .mockResolvedValueOnce(jsonResponse({ plugins: [] }))
      .mockResolvedValueOnce(jsonResponse({ rules: [] }))
      .mockResolvedValueOnce(jsonResponse({ ok: true }))

    await api('/games')
    await api('/games/g1')
    await api('/games/g10')
    await api('/games/g1/intents', { method: 'POST', body: '{}' })
    expect(peekApiCache('/games')).toBeUndefined()
    expect(peekApiCache('/games/g1')).toBeUndefined()
    expect(peekApiCache('/games/g10')).toBeDefined()

    await api('/plugins')
    await api('/rules')
    expect(peekApiCache('/plugins')).toBeDefined()
    expect(peekApiCache('/rules')).toBeDefined()
    await api('/plugins/content/import', { method: 'POST', body: '{}' })
    expect(peekApiCache('/plugins')).toBeUndefined()
    expect(peekApiCache('/rules')).toBeUndefined()
  })

  it('invalidates cached /rules responses when the UI locale changes', async () => {
    invalidateApiCache()
    const prevLocale = i18n.global.locale.value
    try {
      const jsonResponse = (body: unknown) =>
        new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
      const fetchSpy = vi.spyOn(globalThis, 'fetch')
        .mockResolvedValueOnce(jsonResponse({ rules: [{ rule_id: 'dnd5e', rule_name: 'D&D 5e 轻量规则' }] }))
        .mockResolvedValueOnce(jsonResponse({ rules: [{ rule_id: 'dnd5e', rule_name: 'D&D 5e Lite' }] }))

      i18n.global.locale.value = 'zh-CN'
      expect((await api<{ rules: Array<{ rule_name: string }> }>('/rules')).rules[0]?.rule_name).toBe('D&D 5e 轻量规则')
      expect(peekApiCache<{ rules: Array<{ rule_name: string }> }>('/rules')?.rules[0]?.rule_name).toBe('D&D 5e 轻量规则')

      i18n.global.locale.value = 'en'
      expect(peekApiCache('/rules')).toBeUndefined()
      expect((await api<{ rules: Array<{ rule_name: string }> }>('/rules')).rules[0]?.rule_name).toBe('D&D 5e Lite')
      expect(fetchSpy).toHaveBeenCalledTimes(2)
    } finally {
      i18n.global.locale.value = prevLocale
      invalidateApiCache()
    }
  })

  it('keeps a newer in-flight GET entry when an invalidated older request settles', async () => {
    invalidateApiCache()
    const jsonResponse = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    let resolveFirst!: (response: Response) => void
    let resolveSecond!: (response: Response) => void
    vi.spyOn(globalThis, 'fetch')
      .mockImplementationOnce(() => new Promise(resolve => { resolveFirst = resolve }))
      .mockImplementationOnce(() => new Promise(resolve => { resolveSecond = resolve }))

    const first = api<{ round_number: number }>('/games')
    const cacheKey = buildApiUrl('/games')
    const firstInFlight = getInFlight.get(cacheKey)
    expect(firstInFlight).toBeDefined()

    invalidateApiCache('/games')
    expect(getInFlight.has(cacheKey)).toBe(false)

    const second = api<{ round_number: number }>('/games')
    const secondInFlight = getInFlight.get(cacheKey)
    expect(secondInFlight).toBeDefined()
    expect(secondInFlight).not.toBe(firstInFlight)

    resolveFirst(jsonResponse({ round_number: 1 }))
    await first
    expect(getInFlight.get(cacheKey)).toBe(secondInFlight)

    resolveSecond(jsonResponse({ round_number: 2 }))
    await expect(second).resolves.toEqual({ round_number: 2 })
    expect(getInFlight.has(cacheKey)).toBe(false)
    expect(peekApiCache<{ round_number: number }>('/games')?.round_number).toBe(2)
  })
})
