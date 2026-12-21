import { onBeforeUnmount, readonly, ref, toValue, watch, type MaybeRefOrGetter } from 'vue'
import { subscribeActiveGets } from '@/api/client'

export interface DeferredLoadingOptions {
  /** Wait before revealing skeletons so fast (<150ms) responses never flash. */
  delayMs?: number
  /** Wait before revealing the slow-response reassurance + early retry button. */
  slowMs?: number
}

/**
 * Industry-standard deferred loading state machine:
 * - 0..delayMs: stays silent (no skeleton flash on fast local responses)
 * - delayMs..slowMs: reveals layout-matched skeleton
 * - >slowMs: reveals slow-network hint + early retry escape hatch
 */
export function useDeferredLoading(
  loading: MaybeRefOrGetter<boolean>,
  options: DeferredLoadingOptions = {},
) {
  const delayMs = options.delayMs ?? 150
  const slowMs = options.slowMs ?? 4000
  const showSkeleton = ref(false)
  const isSlow = ref(false)
  let delayTimer: ReturnType<typeof setTimeout> | null = null
  let slowTimer: ReturnType<typeof setTimeout> | null = null

  function clearTimers() {
    if (delayTimer) {
      clearTimeout(delayTimer)
      delayTimer = null
    }
    if (slowTimer) {
      clearTimeout(slowTimer)
      slowTimer = null
    }
  }

  watch(
    () => Boolean(toValue(loading)),
    (active) => {
      clearTimers()
      if (!active) {
        showSkeleton.value = false
        isSlow.value = false
        return
      }
      if (delayMs <= 0) {
        showSkeleton.value = true
      } else {
        delayTimer = setTimeout(() => {
          showSkeleton.value = true
          delayTimer = null
        }, delayMs)
      }
      if (slowMs > 0) {
        slowTimer = setTimeout(() => {
          isSlow.value = true
          slowTimer = null
        }, slowMs)
      }
    },
    { immediate: true },
  )

  onBeforeUnmount(clearTimers)

  return {
    showSkeleton: readonly(showSkeleton),
    isSlow: readonly(isSlow),
  }
}

/**
 * Tracks global in-flight GET requests with a short debounce so background
 * SWR refreshes show a subtle top progress bar only when actually noticeable.
 */
export function useGlobalNetworkActivity(delayMs = 220) {
  const active = ref(false)
  const visible = ref(false)
  let timer: ReturnType<typeof setTimeout> | null = null

  const unsubscribe = subscribeActiveGets((count) => {
    active.value = count > 0
    if (count > 0) {
      if (!visible.value && !timer) {
        timer = setTimeout(() => {
          visible.value = true
          timer = null
        }, delayMs)
      }
    } else {
      if (timer) {
        clearTimeout(timer)
        timer = null
      }
      visible.value = false
    }
  })

  onBeforeUnmount(() => {
    unsubscribe()
    if (timer) {
      clearTimeout(timer)
      timer = null
    }
  })

  return {
    active: readonly(active),
    visible: readonly(visible),
  }
}
