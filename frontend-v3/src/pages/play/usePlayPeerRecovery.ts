import { computed, ref, watch, type ComputedRef, type WatchStopHandle } from 'vue'
import type { LocationQuery } from 'vue-router'
import { api } from '@/api/client'
import { activePeerGameClient } from '@/peer/game/bridge'
import { peerErrorI18nKey } from '@/peer/errorText'
import { usePeerSessionStore } from '@/peer/store/peerSession'
import { readLastPeerMode } from '@/peer/store/peerSessionStorage'

export type PlayPeerRecoveryState = 'ready' | 'restoring' | 'manual-repair' | 'lost'

export interface UsePlayPeerRecoveryOptions {
  gameKey: ComputedRef<string>
  routeQuery: ComputedRef<LocationQuery>
  t: (key: string) => string
  onReady: () => void
  onRevoked?: () => void
}

export function usePlayPeerRecovery(options: UsePlayPeerRecoveryOptions) {
  const peerSession = usePeerSessionStore()
  const peerRecoveryState = ref<PlayPeerRecoveryState>('ready')
  const peerRecoveryDetail = ref('')
  let stopWatch: WatchStopHandle | null = null
  let stopLiveWatch: WatchStopHandle | null = null

  const isPeerRoute = computed(() => options.routeQuery.value.peer === '1')

  function clearWatches() {
    stopWatch?.()
    stopWatch = null
    stopLiveWatch?.()
    stopLiveWatch = null
  }

  function watchLiveRevocation() {
    stopLiveWatch?.()
    stopLiveWatch = watch(
      () => [peerSession.state, peerSession.stateDetail] as const,
      ([nextState, detail]) => {
        if (!isPeerRoute.value || peerSession.isHost) return
        if (nextState === 'error' && (detail === 'seat_revoked' || detail === 'invalid_seat_proof')) {
          peerRecoveryState.value = 'lost'
          peerRecoveryDetail.value = options.t('peerRoomGone')
          options.onRevoked?.()
        }
      },
    )
  }

  function initializePeerForPlay(): boolean {
    clearWatches()
    peerRecoveryDetail.value = ''
    const key = options.gameKey.value

    // Host refresh recovery: automatically restore active automatic P2P room
    // with persisted (non-revoked) peer proofs so guests can reconnect seamlessly.
    if (!isPeerRoute.value && !activePeerGameClient()) {
      const saved = peerSession.peekPersistedSession()
      if (saved && saved.isHost && saved.gameKey === key && saved.mode !== 'manual') {
        peerSession.restoreHostOnStartup(api)
      }
      peerRecoveryState.value = 'ready'
      return true
    }

    if (!isPeerRoute.value) {
      peerRecoveryState.value = 'ready'
      return true
    }

    // Active P2P session already present in memory (normal navigation from JoinPage / PeerConnectPage).
    if (activePeerGameClient() || (peerSession.isHost && peerSession.connected)) {
      if (!peerSession.isHost && peerSession.state === 'connected') {
        peerRecoveryState.value = 'ready'
        watchLiveRevocation()
        return true
      }
      if (peerSession.isHost) {
        peerRecoveryState.value = 'ready'
        return true
      }
    }

    // Guest refreshed /play?peer=1 directly without an active client in memory.
    const saved = peerSession.peekPersistedSession()
    if (saved && !saved.isHost && (!key || saved.gameKey === key) && saved.mode !== 'manual') {
      peerRecoveryState.value = 'restoring'
      if (peerSession.state === 'error' || peerSession.state === 'closed') peerSession.stop()
      if (!activePeerGameClient()) peerSession.restore(api)
      stopWatch = watch(
        () => peerSession.state,
        async (next) => {
          if (next !== 'connected' && next !== 'error' && next !== 'closed') return
          stopWatch?.()
          stopWatch = null
          if (next === 'connected') {
            const rebound = peerSession.actorId ? await peerSession.rebindIdentity() : true
            if (rebound) {
              peerRecoveryState.value = 'ready'
              watchLiveRevocation()
              options.onReady()
              return
            }
            peerRecoveryState.value = 'lost'
            peerRecoveryDetail.value = options.t('peerAssignedIdentityFailed')
            return
          }
          peerRecoveryState.value = 'lost'
          const detail = peerSession.stateDetail
          const peerKey = peerErrorI18nKey(detail)
          peerRecoveryDetail.value = (
            detail === 'seat_revoked'
            || detail === 'invalid_seat_proof'
          )
            ? options.t('peerRoomGone')
            : peerKey
              ? options.t(peerKey)
              : (detail || options.t('peerConnectionMissing'))
        },
        { immediate: true },
      )
      return false
    }

    // Manual pairing or expired session cannot auto-recover across full page reload.
    const lastMode = readLastPeerMode()
    peerRecoveryState.value = lastMode === 'manual' ? 'manual-repair' : 'lost'
    peerRecoveryDetail.value = lastMode === 'manual'
      ? options.t('directConnectManualRepairHint')
      : options.t('peerConnectionMissing')
    return false
  }

  return {
    peerSession,
    peerRecoveryState,
    peerRecoveryDetail,
    isPeerRoute,
    initializePeerForPlay,
    clearPeerRecovery: clearWatches,
  }
}
