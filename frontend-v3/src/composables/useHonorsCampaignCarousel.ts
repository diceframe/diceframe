import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

export const HONORS_CAMPAIGN_ROTATE_MS = 7000

export function useHonorsCampaignCarousel(
  campaignCount: () => number,
  rotateMs: number = HONORS_CAMPAIGN_ROTATE_MS,
) {
  const index = ref(0)
  const pausedByHover = ref(false)
  const pausedByFocus = ref(false)
  const prefersReducedMotion = ref(false)
  let timer: number | null = null
  let motionQuery: MediaQueryList | null = null

  function onReducedMotionChange(event: MediaQueryListEvent) {
    prefersReducedMotion.value = event.matches
  }

  watch(campaignCount, count => {
    if (count <= 0) index.value = 0
    else if (index.value >= count) index.value = 0
  })

  function go(delta: number) {
    const total = campaignCount()
    if (total < 2) return
    index.value = ((index.value + delta) % total + total) % total
  }

  function goTo(next: number) {
    if (next < 0 || next >= campaignCount()) return
    index.value = next
  }

  function advance() {
    if (pausedByHover.value || pausedByFocus.value || prefersReducedMotion.value) return
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
    const total = campaignCount()
    if (total < 2) return
    index.value = (index.value + 1) % total
  }

  onMounted(() => {
    if (timer !== null || typeof window === 'undefined') return
    if (typeof window.matchMedia === 'function') {
      motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
      prefersReducedMotion.value = motionQuery.matches
      motionQuery.addEventListener?.('change', onReducedMotionChange)
    }
    timer = window.setInterval(advance, rotateMs)
  })

  onBeforeUnmount(() => {
    if (timer !== null) {
      window.clearInterval(timer)
      timer = null
    }
    motionQuery?.removeEventListener?.('change', onReducedMotionChange)
    motionQuery = null
  })

  return { index, pausedByHover, pausedByFocus, prefersReducedMotion, go, goTo, advance }
}
