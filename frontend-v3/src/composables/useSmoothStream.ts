import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}

/**
 * Smoothly reveals incoming streaming text on requestAnimationFrame at an adaptive
 * reading cadence so bursty LLM chunks glide onto the screen instead of flashing in
 * whole paragraphs at once.
 */
export function useSmoothStream(targetText: Ref<string>, streamKey?: Ref<string | number | null | undefined>) {
  const displayedText = ref(targetText.value || '')
  let rafId: number | null = null
  let lastTs = 0
  let carry = 0

  function stopLoop() {
    if (rafId !== null) {
      window.cancelAnimationFrame(rafId)
      rafId = null
    }
    lastTs = 0
    carry = 0
  }

  function reset() {
    stopLoop()
    displayedText.value = ''
  }

  if (streamKey) {
    watch(streamKey, (next, prev) => {
      if (next !== prev) {
        reset()
        ensureRunning()
      }
    }, { flush: 'sync' })
  }

  function step(ts: number) {
    const target = targetText.value || ''
    if (!target) {
      displayedText.value = ''
      stopLoop()
      return
    }
    if (!target.startsWith(displayedText.value)) {
      // Target was replaced or reset; resync cleanly without jump-glitches
      if (target.length < displayedText.value.length) {
        displayedText.value = target
        stopLoop()
        return
      }
      displayedText.value = ''
    }

    const remaining = target.length - displayedText.value.length
    if (remaining <= 0) {
      stopLoop()
      return
    }

    const dt = lastTs ? Math.min(64, Math.max(8, ts - lastTs)) : 16
    lastTs = ts

    // Adaptive cadence: comfortable reading speed on small deltas, smooth catch-up on large bursts
    const charsPerSec = remaining > 240
      ? 420
      : remaining > 90
        ? 210
        : remaining > 28
          ? 110
          : 58
    carry += (charsPerSec * dt) / 1000
    const advance = Math.max(1, Math.floor(carry))
    carry = Math.max(0, carry - advance)

    // Advance by Unicode code-point-safe slice so surrogate pairs never split
    const nextLen = Math.min(target.length, displayedText.value.length + advance)
    displayedText.value = target.slice(0, nextLen)

    if (displayedText.value.length < target.length) {
      rafId = window.requestAnimationFrame(step)
    } else {
      stopLoop()
    }
  }

  function ensureRunning() {
    const target = targetText.value || ''
    if (!target) {
      displayedText.value = ''
      stopLoop()
      return
    }
    if (prefersReducedMotion() || typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      displayedText.value = target
      stopLoop()
      return
    }
    if (displayedText.value === target) return
    if (rafId === null) {
      lastTs = 0
      rafId = window.requestAnimationFrame(step)
    }
  }

  function flushNow() {
    stopLoop()
    displayedText.value = targetText.value || ''
  }

  watch(targetText, (next) => {
    if (!next) {
      displayedText.value = ''
      stopLoop()
      return
    }
    ensureRunning()
  }, { immediate: true })

  onBeforeUnmount(stopLoop)

  const isTyping = computed(() => Boolean(targetText.value) && displayedText.value.length < targetText.value.length)

  return {
    displayedText,
    isTyping,
    flushNow,
    reset,
  }
}
