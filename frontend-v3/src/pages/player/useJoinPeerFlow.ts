import { ref, watch, type Ref, type WatchStopHandle } from 'vue'
import type { Router } from 'vue-router'
import { api, setCurrentGameKey } from '@/api/client'
import { activePeerGameClient } from '@/peer/game/bridge'
import { peerErrorI18nKey } from '@/peer/errorText'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { readLastPeerMode } from '@/peer/store/peerSessionStorage'

export interface UseJoinPeerFlowOptions {
  gameKey: Ref<string>
  isPeerJoin: Ref<boolean>
  errMsg: Ref<string>
  router: Router
  t: (key: string) => string
  loadRoom: () => Promise<void>
}

const GUEST_SLOW_HINT_MS = 15_000

export function useJoinPeerFlow(options: UseJoinPeerFlowOptions) {
  const peerSession = usePeerSessionStore()
  const peerRestoring = ref(false)
  const peerSlowHint = ref(false)
  let stopPeerWatch: WatchStopHandle | null = null
  let slowTimer: ReturnType<typeof globalThis.setTimeout> | null = null

  function clearSlowTimer() {
    if (slowTimer !== null) {
      globalThis.clearTimeout(slowTimer)
      slowTimer = null
    }
    peerSlowHint.value = false
  }

  function stopPeerFlow() {
    stopPeerWatch?.()
    stopPeerWatch = null
    clearSlowTimer()
  }

  async function finalizeConnectedGuest(fallbackGameKey: string) {
    const savedGameKey = peerSession.gameKey || fallbackGameKey
    if (peerSession.actorId) {
      const rebound = await peerSession.rebindIdentity()
      if (rebound && peerSession.actorId) {
        try { localStorage.setItem(`trpg_play_user_${savedGameKey}`, peerSession.actorId) } catch { /* ignore */ }
        setCurrentGameKey(savedGameKey)
        peerRestoring.value = false
        await options.router.replace({
          name: 'play',
          query: { game: savedGameKey, user: peerSession.actorId, share: '1', peer: '1' },
        })
        return
      }
      if (peerSession.assignedActorId) {
        peerRestoring.value = false
        options.errMsg.value = options.t('peerAssignedIdentityFailed')
        return
      }
    }
    peerRestoring.value = false
    if (savedGameKey) {
      options.gameKey.value = savedGameKey
      await options.loadRoom()
    }
  }

  function formatGuestError(detail: string): string {
    if (!detail || detail === 'peer_closed') return options.t('peerConnectionMissing')
    if (detail === 'seat_revoked' || detail === 'invalid_seat_proof') return options.t('peerRoomGone')
    if (detail.includes('hubless_insecure_context')) return options.t('directConnectRequiresHttps')
    if (detail === 'relay-failed' || detail === 'all_relays_unreachable' || detail.toLowerCase().includes('relay')) {
      return options.t('directConnectAllRelaysUnreachable')
    }
    const peerKey = peerErrorI18nKey(detail)
    if (peerKey) return options.t(peerKey)
    return detail
  }

  function startPeerJoinFlow(): boolean {
    if (!options.isPeerJoin.value) return false
    const key = options.gameKey.value.trim()

    if (!activePeerGameClient()) {
      const errorMatchesGame = !key || peerSession.errorGameKey === key || peerSession.gameKey === key
      if (peerSession.state === 'error' && !peerSession.isHost && errorMatchesGame && peerSession.stateDetail) {
        peerRestoring.value = false
        options.errMsg.value = formatGuestError(peerSession.stateDetail)
        return true
      }
      const saved = peerSession.peekPersistedSession()
      if (saved && !saved.isHost && saved.mode !== 'manual' && (!key || saved.gameKey === key)) {
        peerRestoring.value = true
        peerSession.restore(api)
      } else {
        const lastMode = readLastPeerMode()
        options.errMsg.value = lastMode === 'manual'
          ? options.t('directConnectManualRepairHint')
          : options.t('peerConnectionMissing')
        return true
      }
    }

    const savedGameKey = peerSession.gameKey || key
    if (peerSession.isHost) {
      peerRestoring.value = false
      setCurrentGameKey(savedGameKey)
      void options.router.replace({ name: 'play', query: { game: savedGameKey, peer: '1' } })
      return true
    }

    peerRestoring.value = true
    clearSlowTimer()
    slowTimer = globalThis.setTimeout(() => {
      if (peerRestoring.value) peerSlowHint.value = true
    }, GUEST_SLOW_HINT_MS)
    stopPeerWatch = watch(
      () => peerSession.state,
      async (next) => {
        if (next !== 'connected' && next !== 'error' && next !== 'closed') return
        stopPeerFlow()
        if (next === 'connected') {
          await finalizeConnectedGuest(savedGameKey)
        } else {
          peerRestoring.value = false
          options.errMsg.value = formatGuestError(peerSession.stateDetail)
        }
      },
      { immediate: true },
    )
    return true
  }

  function retryPeerJoin() {
    stopPeerFlow()
    options.errMsg.value = ''
    if (peerSession.state === 'error' || peerSession.state === 'closed') {
      peerSession.stop()
    }
    startPeerJoinFlow()
  }

  return {
    peerSession,
    peerRestoring,
    peerSlowHint,
    startPeerJoinFlow,
    retryPeerJoin,
    stopPeerFlow,
  }
}
