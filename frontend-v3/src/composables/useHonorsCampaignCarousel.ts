import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

export const HONORS_CAMPAIGN_ROTATE_MS = 7000

export function useHonorsCampaignCarousel(
  campaignCount: () => number,
  rotateMs: number = HONORS_CAMPAIGN_ROTATE_MS,
) {
  const index = ref(0)
  const pausedByHover = ref(false)
  const pausedByFocus = ref(false)
  const pausedByUser = ref(false)
  const prefersReducedMotion = ref(false)
  let timer: number | null = null
  let mounted = false
  let motionQuery: MediaQueryList | null = null

  function clearTimer() {
    if (timer !== null && typeof window !== 'undefined') {
      window.clearInterval(timer)
      timer = null
    }
  }

  function startTimer() {
    clearTimer()
    if (!mounted || typeof window === 'undefined') return
    if (pausedByUser.value || prefersReducedMotion.value) return
    timer = window.setInterval(advance, rotateMs)
  }

  function onReducedMotionChange(event: MediaQueryListEvent) {
    prefersReducedMotion.value = event.matches
    startTimer()
  }

  watch(campaignCount, count => {
    if (count <= 0) index.value = 0
    else if (index.value >= count) index.value = 0
  })

  // User pause/resume (WCAG 2.2.2) and reduced-motion both stop the auto-rotation timer.
  watch(pausedByUser, () => startTimer(), { flush: 'sync' })

  function go(delta: number) {
    const total = campaignCount()
    if (total < 2) return
    index.value = ((index.value + delta) % total + total) % total
    // Manual navigation restarts the interval so content never advances immediately afterwards.
    startTimer()
  }

  function goTo(next: number) {
    if (next < 0 || next >= campaignCount()) return
    index.value = next
    startTimer()
  }

  function togglePaused() {
    pausedByUser.value = !pausedByUser.value
  }

  function advance() {
    if (pausedByUser.value || pausedByHover.value || pausedByFocus.value || prefersReducedMotion.value) return
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
    const total = campaignCount()
    if (total < 2) return
    index.value = (index.value + 1) % total
  }

  onMounted(() => {
    mounted = true
    if (typeof window === 'undefined') return
    if (typeof window.matchMedia === 'function') {
      motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
      prefersReducedMotion.value = motionQuery.matches
      motionQuery.addEventListener?.('change', onReducedMotionChange)
    }
    startTimer()
  })

  onBeforeUnmount(() => {
    mounted = false
    clearTimer()
    motionQuery?.removeEventListener?.('change', onReducedMotionChange)
    motionQuery = null
  })

  return {
    index,
    pausedByHover,
    pausedByFocus,
    pausedByUser,
    prefersReducedMotion,
    go,
    goTo,
    togglePaused,
    advance,
  }
}
