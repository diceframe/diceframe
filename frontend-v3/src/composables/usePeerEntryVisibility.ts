import { readonly, ref } from 'vue'
import { catalogApi } from '@/api/endpoints'

export interface RendezvousConfigLike {
  entry_visible?: unknown
}

export type RendezvousConfigFetcher = () => Promise<RendezvousConfigLike | null | undefined>

const sharedVisible = ref(false)
const sharedLoaded = ref(false)
let inflight: Promise<boolean> | null = null

/**
 * Strict fail-closed evaluation of Hub rendezvous `entry_visible`.
 * Only an explicit boolean `true` enables P2P entry points.
 */
export function evaluatePeerEntryVisible(config: RendezvousConfigLike | null | undefined): boolean {
  return config?.entry_visible === true
}

export async function refreshPeerEntryVisibility(
  fetcher: RendezvousConfigFetcher = () => catalogApi.rendezvousConfig(),
  force = false,
): Promise<boolean> {
  if (!force && inflight) return inflight
  const run = (async () => {
    try {
      const config = await fetcher()
      sharedVisible.value = evaluatePeerEntryVisible(config)
    } catch {
      // Fail closed: an unavailable Hub cannot establish a new rendezvous session.
      sharedVisible.value = false
    } finally {
      sharedLoaded.value = true
      inflight = null
    }
    return sharedVisible.value
  })()
  inflight = run
  return run
}

export function resetPeerEntryVisibilityForTest() {
  sharedVisible.value = false
  sharedLoaded.value = false
  inflight = null
}

export function usePeerEntryVisibility() {
  return {
    peerEntryVisible: readonly(sharedVisible),
    loaded: readonly(sharedLoaded),
    refresh: (force = false) => refreshPeerEntryVisibility(undefined, force),
  }
}
