import { computed, onBeforeUnmount, ref } from 'vue'
import { invalidateApiCache } from '@/api/client'

export type PageRefreshHandler = () => unknown | Promise<unknown>

const handlers = new Set<PageRefreshHandler>()
const handlerCount = ref(0)
const refreshing = ref(false)

/**
 * Register a refresh callback for the currently mounted page or card.
 * Clicking the unified refresh button in the AppShell header invalidates the
 * API cache and invokes every active handler in parallel.
 * Automatically unregisters when the owning component unmounts.
 */
export function usePageRefresh(handler: PageRefreshHandler): () => void {
  handlers.add(handler)
  handlerCount.value = handlers.size
  const unregister = () => {
    if (handlers.delete(handler)) {
      handlerCount.value = handlers.size
    }
  }
  onBeforeUnmount(unregister)
  return unregister
}

/**
 * Consumer hook for the AppShell unified refresh button.
 */
export function useGlobalPageRefresh(fallback?: PageRefreshHandler) {
  const hasHandlers = computed(() => handlerCount.value > 0)

  async function triggerRefresh(): Promise<void> {
    if (refreshing.value) return
    refreshing.value = true
    try {
      invalidateApiCache()
      const active = handlers.size > 0 ? [...handlers] : (fallback ? [fallback] : [])
      await Promise.allSettled(active.map(fn => Promise.resolve().then(() => fn())))
    } finally {
      refreshing.value = false
    }
  }

  return {
    hasHandlers,
    refreshing: computed(() => refreshing.value),
    triggerRefresh,
  }
}

/** Test-only helper to clear any leaked global registrations between specs. */
export function _resetPageRefreshRegistryForTest(): void {
  handlers.clear()
  handlerCount.value = 0
  refreshing.value = false
}
