import { onBeforeUnmount, ref, type Ref } from 'vue'
import { openGameEventSource } from '@/api/client'
import { activePeerGameClient } from '@/peer/game/bridge'

export interface UseGameStreamOptions {
  gameKey: Ref<string>
  onRefresh: () => void
  debounceMs?: number
}

/**
 * Manages live SSE / P2P game event streaming with narration delta streaming,
 * exponential backoff reconnection, epoch guards, and unmount cleanup.
 */
export function useGameStream(options: UseGameStreamOptions) {
  const debounceMs = options.debounceMs ?? 320
  const liveNarration = ref('')
  const disconnected = ref(false)

  let streamEpoch = 0
  let eventSource: EventSource | null = null
  let unsubPeer: (() => void) | null = null
  let refreshTimer: number | null = null
  let reconnectTimer: number | null = null
  let retryCount = 0

  function closeStream() {
    streamEpoch += 1
    if (refreshTimer !== null) {
      window.clearTimeout(refreshTimer)
      refreshTimer = null
    }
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

  async function connectStream() {
    closeStream()
    const epoch = streamEpoch
    const key = options.gameKey.value
    if (!key) return

    const scheduleRefresh = () => {
      if (epoch !== streamEpoch) return
      liveNarration.value = ''
      if (refreshTimer !== null) window.clearTimeout(refreshTimer)
      refreshTimer = window.setTimeout(() => {
        if (epoch !== streamEpoch) return
        options.onRefresh()
      }, debounceMs)
    }

    const peerClient = activePeerGameClient()
    if (peerClient && peerClient.handlesGamePath(`/games/${encodeURIComponent(key)}`)) {
      disconnected.value = false
      unsubPeer = peerClient.subscribe(scheduleRefresh)
      return
    }

    try {
      const es = await openGameEventSource(key)
      if (epoch !== streamEpoch) {
        es.close()
        return
      }
      eventSource = es
      disconnected.value = false
      retryCount = 0

      es.onopen = () => {
        disconnected.value = false
        retryCount = 0
      }

      es.onerror = () => {
        if (epoch !== streamEpoch) return
        disconnected.value = true
        es.close()
        eventSource = null
        const delay = Math.min(15000, 1500 * Math.pow(2, retryCount++))
        reconnectTimer = window.setTimeout(() => {
          if (epoch === streamEpoch) void connectStream()
        }, delay)
      }

      es.onmessage = (ev) => {
        try {
          const data = JSON.parse(ev.data || '{}') as Record<string, unknown>
          if (data.type === 'baseline' || data.type === 'heartbeat') return
          if (data.type === 'narration_delta' && typeof data.delta === 'string') {
            liveNarration.value += data.delta
            return
          }
          if (data.type === 'narration_reset') {
            liveNarration.value = ''
            return
          }
        } catch { /* fallback refresh */ }
        scheduleRefresh()
      }

      es.addEventListener('narration_delta', (ev) => {
        try {
          const data = JSON.parse((ev as MessageEvent).data || '{}') as Record<string, unknown>
          if (typeof data.delta === 'string') liveNarration.value += data.delta
        } catch { /* ignore */ }
      })
      es.addEventListener('narration_reset', () => {
        liveNarration.value = ''
      })
      es.addEventListener('update', scheduleRefresh)
      es.addEventListener('round', scheduleRefresh)
      es.addEventListener('tactical_scene', scheduleRefresh)
    } catch { /* ignore */ }
  }

  onBeforeUnmount(closeStream)

  return {
    liveNarration,
    disconnected,
    connectStream,
    closeStream,
  }
}
