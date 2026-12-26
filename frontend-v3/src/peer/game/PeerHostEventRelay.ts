import { buildApiUrl } from '@/api/client'
import type { PeerLocalApiExecutor } from '@/peer/game/PeerHostGameBridge'
import type { PeerGameEventPayload } from '@/peer/game/protocol'

export type SeatEventEmitter = (peerId: string, event: PeerGameEventPayload) => void

export type SeatEventSourceFactory = (url: string) => EventSource

interface SeatSubscription {
  actorId: string
  cursor: string
  source: EventSource | null
  reconnectTimer: number | null
  closed: boolean
  retryCount: number
}

const MAX_RECONNECT_DELAY_MS = 15_000
const BASE_RECONNECT_DELAY_MS = 1_500

/**
 * Opens a dedicated, backend-filtered per-seat SSE stream on the host for each
 * bound P2P guest (`share=1&user={actorId}&delegate=1`) and forwards ONLY that
 * seat's authorized events to that specific peerId.
 *
 * Never subscribes to raw owner SSE; private logs, hidden rolls, GM narration
 * drafts, and other seats' private messages never leave the backend for an
 * unauthorized peer.
 */
export class PeerHostEventRelay {
  private readonly subscriptions = new Map<string, SeatSubscription>()
  private disposed = false

  constructor(
    private readonly gameKey: string,
    private readonly localApi: PeerLocalApiExecutor,
    private readonly emitEvent: SeatEventEmitter,
    private readonly createEventSource: SeatEventSourceFactory = url => (
      new EventSource(url, { withCredentials: true })
    ),
  ) {}

  watchSeat(peerId: string, actorId: string): void {
    if (this.disposed || !peerId || !actorId) return
    const existing = this.subscriptions.get(peerId)
    if (existing && existing.actorId === actorId && !existing.closed) return
    this.unwatchPeer(peerId)
    if (typeof EventSource === 'undefined' && this.createEventSource === undefined) return
    const sub: SeatSubscription = {
      actorId,
      cursor: '',
      source: null,
      reconnectTimer: null,
      closed: false,
      retryCount: 0,
    }
    this.subscriptions.set(peerId, sub)
    void this.openStream(peerId, sub)
  }

  unwatchPeer(peerId: string): void {
    const sub = this.subscriptions.get(peerId)
    if (!sub) return
    sub.closed = true
    if (sub.reconnectTimer !== null) {
      window.clearTimeout(sub.reconnectTimer)
      sub.reconnectTimer = null
    }
    if (sub.source) {
      sub.source.close()
      sub.source = null
    }
    this.subscriptions.delete(peerId)
  }

  closeAll(): void {
    this.disposed = true
    for (const peerId of [...this.subscriptions.keys()]) {
      this.unwatchPeer(peerId)
    }
  }

  private async openStream(peerId: string, sub: SeatSubscription): Promise<void> {
    if (this.disposed || sub.closed) return
    const game = encodeURIComponent(this.gameKey)
    const query = `share=1&user=${encodeURIComponent(sub.actorId)}&delegate=1`
    try {
      const ticketRes = await this.localApi(`/games/${game}/sse-ticket?${query}`, { method: 'POST' })
      if (this.disposed || sub.closed) return
      const ticket = typeof (ticketRes as Record<string, unknown>)?.ticket === 'string'
        ? String((ticketRes as Record<string, unknown>).ticket)
        : ''
      if (!ticket) {
        this.scheduleReconnect(peerId, sub)
        return
      }
      const params = new URLSearchParams({ ticket })
      if (sub.cursor) params.set('cursor', sub.cursor)
      const url = buildApiUrl(`/games/${game}/sse?${params.toString()}`)
      const es = this.createEventSource(url)
      if (this.disposed || sub.closed) {
        es.close()
        return
      }
      sub.source = es
      es.onopen = () => {
        if (sub.closed) return
        sub.retryCount = 0
      }
      es.onmessage = (ev: MessageEvent) => {
        if (sub.closed) return
        if (ev.lastEventId) sub.cursor = ev.lastEventId
        const parsed = safeJson(ev.data)
        const eventType = String(parsed?.type || parsed?.event_type || 'refresh')
        const sanitized = sanitizeForwardedPayload(eventType, parsed)
        this.emitEvent(peerId, {
          event: 'sse.event',
          event_type: eventType,
          ...(sub.cursor ? { cursor: sub.cursor } : {}),
          ...(sanitized ? { payload: sanitized } : {}),
        })
      }
      es.addEventListener('revoked', (ev: Event) => {
        if (sub.closed) return
        const parsed = safeJson((ev as MessageEvent).data)
        this.emitEvent(peerId, {
          event: 'sse.revoked',
          error_code: typeof parsed?.error_code === 'string' ? parsed.error_code : 'PLAYER_ACCESS_CLOSED',
          needs_room_password: Boolean(parsed?.needs_room_password),
        })
        this.unwatchPeer(peerId)
      })
      for (const named of ['narration_delta', 'narration_reset', 'story_update', 'tactical_scene'] as const) {
        es.addEventListener(named, (ev: Event) => {
          if (sub.closed) return
          const parsed = safeJson((ev as MessageEvent).data)
          const eventType = named === 'tactical_scene' ? 'tactical_scene_updated' : named
          const sanitized = sanitizeForwardedPayload(eventType, parsed)
          this.emitEvent(peerId, {
            event: 'sse.event',
            event_type: eventType,
            ...(sanitized ? { payload: sanitized } : {}),
          })
        })
      }
      es.onerror = () => {
        if (sub.closed) return
        es.close()
        if (sub.source === es) sub.source = null
        this.scheduleReconnect(peerId, sub)
      }
    } catch {
      if (!this.disposed && !sub.closed) {
        this.scheduleReconnect(peerId, sub)
      }
    }
  }

  private scheduleReconnect(peerId: string, sub: SeatSubscription): void {
    if (this.disposed || sub.closed || sub.reconnectTimer !== null) return
    const delay = Math.min(MAX_RECONNECT_DELAY_MS, BASE_RECONNECT_DELAY_MS * Math.pow(2, sub.retryCount++))
    sub.reconnectTimer = window.setTimeout(() => {
      sub.reconnectTimer = null
      if (!this.disposed && !sub.closed) void this.openStream(peerId, sub)
    }, delay)
  }
}

function safeJson(raw: unknown): Record<string, unknown> | null {
  if (typeof raw !== 'string' || !raw.trim()) return null
  try {
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null
  } catch {
    return null
  }
}

/**
 * Only forward fields that `useGameStream` / `gameSse` legitimately consumes;
 * never leak internal server metadata.
 */
function sanitizeForwardedPayload(
  eventType: string,
  raw: Record<string, unknown> | null,
): Record<string, unknown> | undefined {
  if (!raw) return undefined
  if (eventType === 'narration_delta' && typeof raw.text === 'string') {
    return { type: eventType, text: raw.text }
  }
  if (eventType === 'narration_reset') {
    return { type: eventType, ...(typeof raw.reason === 'string' ? { reason: raw.reason } : {}) }
  }
  if (eventType === 'story_update' && raw.story && typeof raw.story === 'object') {
    return { type: eventType, story: raw.story }
  }
  return { type: eventType }
}
