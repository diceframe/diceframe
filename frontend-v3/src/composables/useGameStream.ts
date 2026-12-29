import { onBeforeUnmount, ref, type Ref } from 'vue'
import { api, buildApiUrl, invalidateApiCache, openGameEventSource } from '@/api/client'
import type { StorySequence } from '@/api/types'
import { activeGuestRelaySession, buildGuestRelayEventsUrl } from '@/features/peer/guestSession'
import { activePeerGameClient } from '@/peer/game/bridge'
import type { PeerGameEventPayload } from '@/peer/game/protocol'
import { isStorySequence } from '@/features/play/story/story'
import {
  gameSseEffect,
  gameSseRefreshScope,
  updatedGameSseCursor,
  type GameRefreshScope,
  type GameSsePayload,
} from './gameSse'

export interface UseGameStreamOptions {
  gameKey: Ref<string>
  onRefresh: (scope?: GameRefreshScope[]) => void
  onTacticalUpdate?: () => void
  onAccessClosed?: () => void
  onRoomPasswordRequired?: () => void
  openSource?: (gameKey: string, cursor: string) => Promise<EventSource>
  debounceMs?: number
}

async function defaultOpenSource(gameKey: string, cursor: string): Promise<EventSource> {
  if (!cursor) return openGameEventSource(gameKey)
  const { ticket } = await api<{ ticket: string }>(`/games/${encodeURIComponent(gameKey)}/sse-ticket`, { method: 'POST' })
  const relayUrl = activeGuestRelaySession()?.gameKey === gameKey
    ? buildGuestRelayEventsUrl(ticket, cursor)
    : null
  if (relayUrl) {
    return new EventSource(relayUrl, { withCredentials: true })
  }
  const params = new URLSearchParams({ ticket, cursor })
  return new EventSource(buildApiUrl(`/games/${encodeURIComponent(gameKey)}/sse?${params.toString()}`), {
    withCredentials: true,
  })
}

/**
 * Manages live SSE / P2P game event streaming with narration delta (`payload.text`),
 * live dialogue `story_update`, Last-Event-ID cursor tracking, narrow domain refresh scopes,
 * revocation handling (`PLAYER_ACCESS_CLOSED` & `needs_room_password`), exponential backoff
 * reconnection, epoch guards, and unmount cleanup.
 */
export function useGameStream(options: UseGameStreamOptions) {
  const debounceMs = options.debounceMs ?? 240
  const liveNarration = ref('')
  const liveStory = ref<StorySequence | null>(null)
  const streamResetReason = ref('')
  const disconnected = ref(false)
  const accessClosed = ref(false)
  const needsRoomPassword = ref(false)
  const eventCursor = ref('')

  let streamEpoch = 0
  let disposed = false
  let activeGameKey = ''
  let eventSource: EventSource | null = null
  let unsubPeer: (() => void) | null = null
  let refreshTimer: number | null = null
  let reconnectTimer: number | null = null
  let retryCount = 0
  let pendingRefresh: { scope?: GameRefreshScope[] } | null = null
  let replaceNarrationOnNextDelta = false

  function clearPendingRefresh() {
    if (refreshTimer !== null) {
      window.clearTimeout(refreshTimer)
      refreshTimer = null
    }
    pendingRefresh = null
  }

  function closeStream() {
    streamEpoch += 1
    replaceNarrationOnNextDelta = false
    clearPendingRefresh()
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (unsubPeer) {
      unsubPeer()
      unsubPeer = null
    }
    if (eventSource) {
      eventSource.close()
      eventSource = null
    }
  }

  const RETRY_RESET_REASONS = new Set([
    'length_retry',
    'protocol_retry',
    'story_retry',
    'dice_retry',
    'quality_retry',
  ])

  function clearLiveNarration() {
    replaceNarrationOnNextDelta = false
    liveNarration.value = ''
    liveStory.value = null
    streamResetReason.value = ''
  }

  function appendNarrationDelta(text: string) {
    streamResetReason.value = ''
    if (replaceNarrationOnNextDelta) {
      replaceNarrationOnNextDelta = false
      liveNarration.value = text
      return
    }
    liveNarration.value += text
  }

  function handleNarrationReset(reason?: unknown) {
    const code = typeof reason === 'string' ? reason : ''
    // `story_sync` finalizes speaker IDs / bounded dialogue right before commit;
    // keep the current liveStory/liveNarration onscreen until the immediately
    // following delta + story_update replace them in place (no skeleton/prose flash).
    if (code === 'story_sync' && (liveStory.value?.segments?.length || liveNarration.value)) {
      replaceNarrationOnNextDelta = true
      streamResetReason.value = ''
      return
    }
    replaceNarrationOnNextDelta = false
    liveNarration.value = ''
    liveStory.value = null
    streamResetReason.value = RETRY_RESET_REASONS.has(code) ? code : ''
  }

  async function connectStream() {
    if (disposed) return
    closeStream()
    const epoch = streamEpoch
    const key = options.gameKey.value
    if (!key) return
    if (key !== activeGameKey) {
      activeGameKey = key
      eventCursor.value = ''
      accessClosed.value = false
      needsRoomPassword.value = false
      disconnected.value = false
      retryCount = 0
      clearLiveNarration()
    }
    if (accessClosed.value) return

    const scheduleRefresh = (scope?: GameRefreshScope[] | null) => {
      if (epoch !== streamEpoch) return
      if (scope === null) return
      if (pendingRefresh) {
        if (pendingRefresh.scope && scope) {
          pendingRefresh.scope = [...new Set([...pendingRefresh.scope, ...scope])]
        } else {
          pendingRefresh.scope = undefined
        }
      } else {
        pendingRefresh = { scope }
      }
      if (refreshTimer !== null) window.clearTimeout(refreshTimer)
      refreshTimer = window.setTimeout(() => {
        if (epoch !== streamEpoch) return
        const nextScope = pendingRefresh?.scope
        pendingRefresh = null
        refreshTimer = null
        options.onRefresh(nextScope)
      }, debounceMs)
    }

    const reconcileScopes: GameRefreshScope[] = ['detail', 'players', 'log', 'private', 'gameplay']
    const reconcileSnapshot = () => {
      if (epoch !== streamEpoch) return
      invalidateApiCache(`/games/${encodeURIComponent(key)}`)
      scheduleRefresh([...reconcileScopes])
    }

    const handleRevoked = (payload: GameSsePayload | null) => {
      if (epoch !== streamEpoch) return
      if (payload?.error_code === 'PLAYER_ACCESS_CLOSED' || payload?.error_code === 'SEAT_TOKEN_INVALID') {
        accessClosed.value = true
        disconnected.value = false
        closeStream()
        options.onAccessClosed?.()
        return
      }
      if (payload?.needs_room_password === true || payload?.error_code === 'ROOM_TOKEN_INVALID') {
        needsRoomPassword.value = true
        disconnected.value = false
        closeStream()
        options.onRoomPasswordRequired?.()
      }
    }

    const dispatchPayload = (payload: GameSsePayload | null) => {
      if (epoch !== streamEpoch) return
      const effect = gameSseEffect(payload)
      if (effect === 'baseline') {
        reconcileSnapshot()
        return
      }
      if (effect === 'narration-delta') {
        if (typeof payload?.text === 'string' && payload.text) {
          appendNarrationDelta(payload.text)
        }
        return
      }
      if (effect === 'narration-reset') {
        handleNarrationReset(payload?.reason)
        return
      }
      if (effect === 'story-update') {
        replaceNarrationOnNextDelta = false
        if (isStorySequence(payload?.story)) {
          streamResetReason.value = ''
          liveStory.value = payload.story
        }
        return
      }
      const type = String(payload?.type || payload?.event_type || '')
      if (type === 'tactical_scene_updated') {
        options.onTacticalUpdate?.()
        return
      }
      const scope = gameSseRefreshScope(type)
      if (scope === null) return
      if (activeGameKey) invalidateApiCache(`/games/${encodeURIComponent(activeGameKey)}`)
      scheduleRefresh(scope)
    }

    const peerClient = activePeerGameClient()
    if (peerClient && peerClient.handlesGamePath(`/games/${encodeURIComponent(key)}`)) {
      disconnected.value = false
      const handlePeerEvent = (peerEvent: PeerGameEventPayload) => {
        if (epoch !== streamEpoch) return
        if (peerEvent.cursor) {
          eventCursor.value = updatedGameSseCursor(eventCursor.value, peerEvent.cursor)
        }
        if (peerEvent.event === 'sse.revoked') {
          handleRevoked({
            error_code: peerEvent.error_code,
            needs_room_password: peerEvent.needs_room_password,
          })
          return
        }
        if (peerEvent.event === 'sse.event') {
          const payload: GameSsePayload = {
            ...(peerEvent.payload || {}),
            ...(peerEvent.event_type ? { type: peerEvent.event_type } : {}),
          }
          dispatchPayload(payload)
          return
        }
        if (activeGameKey) invalidateApiCache(`/games/${encodeURIComponent(activeGameKey)}`)
        scheduleRefresh(undefined)
      }
      if (typeof peerClient.subscribeEvents === 'function') {
        unsubPeer = peerClient.subscribeEvents(handlePeerEvent)
      } else {
        unsubPeer = peerClient.subscribe(() => {
          if (activeGameKey) invalidateApiCache(`/games/${encodeURIComponent(activeGameKey)}`)
          scheduleRefresh(undefined)
        })
      }
      // Reconcile once upon subscribing so changes between initial snapshot and
      // P2P event subscription are never missed (T08).
      reconcileSnapshot()
      return
    }

    try {
      const opener = options.openSource || defaultOpenSource
      const resumeCursor = eventCursor.value
      const es = await opener(key, resumeCursor)
      if (disposed || epoch !== streamEpoch) {
        es.close()
        return
      }
      eventSource = es

      es.onopen = () => {
        if (epoch !== streamEpoch) return
        disconnected.value = false
        retryCount = 0
        if (resumeCursor) reconcileSnapshot()
      }

      es.onerror = () => {
        if (epoch !== streamEpoch || accessClosed.value || needsRoomPassword.value) return
        disconnected.value = true
        es.close()
        eventSource = null
        reconcileSnapshot()
        const delay = Math.min(15000, 1500 * Math.pow(2, retryCount++))
        reconnectTimer = window.setTimeout(() => {
          if (epoch === streamEpoch) void connectStream()
        }, delay)
      }

      es.onmessage = (ev) => {
        if (epoch !== streamEpoch) return
        disconnected.value = false
        if (ev.lastEventId) {
          eventCursor.value = updatedGameSseCursor(eventCursor.value, ev.lastEventId)
        }
        let payload: GameSsePayload | null
        try {
          payload = JSON.parse(ev.data || '{}') as GameSsePayload
        } catch {
          payload = null
        }
        dispatchPayload(payload)
      }

      es.addEventListener('revoked', (ev) => {
        if (epoch !== streamEpoch) return
        let payload: GameSsePayload | null
        try {
          payload = JSON.parse((ev as MessageEvent).data || '{}') as GameSsePayload
        } catch {
          payload = null
        }
        handleRevoked(payload)
      })

      es.addEventListener('narration_delta', (ev) => {
        if (epoch !== streamEpoch) return
        try {
          const data = JSON.parse((ev as MessageEvent).data || '{}') as GameSsePayload
          if (typeof data.text === 'string' && data.text) {
            appendNarrationDelta(data.text)
          }
        } catch { /* ignore */ }
      })
      es.addEventListener('narration_reset', (ev) => {
        if (epoch !== streamEpoch) return
        let reason: unknown
        try {
          const data = JSON.parse((ev as MessageEvent).data || '{}') as GameSsePayload
          reason = data.reason
        } catch { /* ignore */ }
        handleNarrationReset(reason)
      })
      es.addEventListener('story_update', (ev) => {
        if (epoch !== streamEpoch) return
        replaceNarrationOnNextDelta = false
        try {
          const data = JSON.parse((ev as MessageEvent).data || '{}') as GameSsePayload
          if (isStorySequence(data.story)) {
            streamResetReason.value = ''
            liveStory.value = data.story
          }
        } catch { /* ignore */ }
      })
      es.addEventListener('update', () => scheduleRefresh(undefined))
      es.addEventListener('round', () => scheduleRefresh(undefined))
      es.addEventListener('round_failed', () => {
        if (epoch !== streamEpoch) return
        if (activeGameKey) invalidateApiCache(`/games/${encodeURIComponent(activeGameKey)}`)
        scheduleRefresh(['detail'])
      })
      es.addEventListener('tactical_scene', () => options.onTacticalUpdate?.())
    } catch {
      if (epoch !== streamEpoch) return
      disconnected.value = true
      reconcileSnapshot()
      const delay = Math.min(15000, 1500 * Math.pow(2, retryCount++))
      reconnectTimer = window.setTimeout(() => {
        if (epoch === streamEpoch) void connectStream()
      }, delay)
    }
  }

  function reconnectNow() {
    accessClosed.value = false
    needsRoomPassword.value = false
    retryCount = 0
    void connectStream()
  }

  onBeforeUnmount(() => {
    disposed = true
    closeStream()
  })

  return {
    liveNarration,
    liveStory,
    streamResetReason,
    disconnected,
    accessClosed,
    needsRoomPassword,
    eventCursor,
    clearLiveNarration,
    connectStream,
    closeStream,
    reconnectNow,
  }
}
