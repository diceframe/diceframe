import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import {
  normalizeEmotion,
  type VnBeatItem,
  type VnPlaybackState,
  type VnStorySegmentInput,
} from '../engine/types'

export interface UseVnPlaybackQueueOptions {
  segments: Ref<VnStorySegmentInput[]>
  liveSegments?: Ref<VnStorySegmentInput[] | null | undefined>
  isStreaming?: Ref<boolean>
  round?: Ref<number>
  ttsSpeaking?: Ref<boolean>
  charIntervalMs?: number
  enableKeyboard?: boolean
  onBeatChange?: (beat: VnBeatItem | null, index: number) => void
  onTailReached?: () => void
}

function normalizeSegmentsToBeats(
  rawSegments: VnStorySegmentInput[],
  round: number,
): VnBeatItem[] {
  return rawSegments
    .filter((seg) => seg && typeof seg.text === 'string')
    .map((seg, index) => ({
      id: seg.id || `r${round}-s${index}`,
      round,
      index,
      kind: seg.kind === 'dialogue' ? 'dialogue' : 'narration',
      text: seg.text,
      speakerId: seg.speaker_id || undefined,
      speakerName: seg.speaker_name || undefined,
      emotion: normalizeEmotion(seg.emotion),
      portrait: seg.portrait ?? null,
      voiceProfile: typeof seg.voice_profile === 'string' ? seg.voice_profile : undefined,
    }))
}

function computeAutoPlayDelayMs(text: string): number {
  const scaled = 900 + text.length * 42
  return Math.min(Math.max(scaled, 1200), 3500)
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!target || typeof target !== 'object') return false
  const el = target as { tagName?: string; isContentEditable?: boolean }
  const tag = String(el.tagName || '').toUpperCase()
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || Boolean(el.isContentEditable)
}

/**
 * Beat-by-beat visual novel playback queue consuming committed `story.segments`
 * and optional streaming `liveStory.segments`.
 * Handles typewriter reveal, auto-play with TTS awareness, skip mode, hide-UI,
 * keyboard shortcuts, and full timer/listener cleanup on unmount.
 */
export function useVnPlaybackQueue(options: UseVnPlaybackQueueOptions) {
  const charIntervalMs = Math.max(8, options.charIntervalMs ?? 28)
  const enableKeyboard = options.enableKeyboard ?? true

  const beats = ref<VnBeatItem[]>([])
  const currentIndex = ref(0)
  const revealedChars = ref(0)
  const autoPlay = ref(false)
  const skipTyping = ref(false)
  const hideUi = ref(false)

  let typingTimer: ReturnType<typeof setInterval> | null = null
  let autoPlayTimer: ReturnType<typeof setTimeout> | null = null
  let lastRound = options.round?.value ?? 0
  let lastFirstId = ''
  let tailNotifiedForKey = ''

  const currentStreaming = computed(() => Boolean(options.isStreaming?.value))
  const currentBeat = computed<VnBeatItem | null>(() => beats.value[currentIndex.value] ?? null)
  const isTyping = computed(() => {
    const beat = currentBeat.value
    if (!beat) return false
    return revealedChars.value < beat.text.length
  })
  const visibleText = computed(() => {
    const beat = currentBeat.value
    if (!beat) return ''
    return beat.text.slice(0, revealedChars.value)
  })
  const isAtTail = computed(() => {
    if (currentStreaming.value) return false
    if (!beats.value.length) return true
    return currentIndex.value >= beats.value.length - 1 && !isTyping.value
  })
  const progressRatio = computed(() => {
    if (!beats.value.length) return 1
    return (currentIndex.value + 1) / beats.value.length
  })

  const state = computed<VnPlaybackState>(() => ({
    beats: beats.value,
    currentIndex: currentIndex.value,
    revealedChars: revealedChars.value,
    isTyping: isTyping.value,
    isStreaming: currentStreaming.value,
    autoPlay: autoPlay.value,
    skipTyping: skipTyping.value,
    hideUi: hideUi.value,
    isAtTail: isAtTail.value,
  }))

  function clearTypingTimer() {
    if (typingTimer !== null) {
      clearInterval(typingTimer)
      typingTimer = null
    }
  }

  function clearAutoPlayTimer() {
    if (autoPlayTimer !== null) {
      clearTimeout(autoPlayTimer)
      autoPlayTimer = null
    }
  }

  function maybeNotifyTail() {
    if (!isAtTail.value) return
    const key = `${lastRound}:${beats.value.length}:${currentIndex.value}`
    if (key === tailNotifiedForKey) return
    tailNotifiedForKey = key
    options.onTailReached?.()
  }

  function scheduleAutoPlayIfReady() {
    clearAutoPlayTimer()
    if (!autoPlay.value || isTyping.value || options.ttsSpeaking?.value) return
    const beat = currentBeat.value
    if (!beat) return
    if (currentIndex.value >= beats.value.length - 1) return

    const delay = computeAutoPlayDelayMs(beat.text)
    autoPlayTimer = setTimeout(() => {
      autoPlayTimer = null
      if (!autoPlay.value || options.ttsSpeaking?.value || isTyping.value) return
      if (currentIndex.value < beats.value.length - 1) {
        goToIndex(currentIndex.value + 1)
      }
    }, delay)
  }

  function startTypewriterForCurrent() {
    clearTypingTimer()
    clearAutoPlayTimer()
    const beat = currentBeat.value
    if (!beat) {
      revealedChars.value = 0
      maybeNotifyTail()
      return
    }
    if (skipTyping.value || beat.text.length === 0) {
      revealedChars.value = beat.text.length
      maybeNotifyTail()
      scheduleAutoPlayIfReady()
      return
    }
    if (revealedChars.value >= beat.text.length) {
      maybeNotifyTail()
      scheduleAutoPlayIfReady()
      return
    }
    typingTimer = setInterval(() => {
      const active = currentBeat.value
      if (!active) {
        clearTypingTimer()
        return
      }
      if (revealedChars.value < active.text.length) {
        revealedChars.value += 1
      }
      if (revealedChars.value >= active.text.length) {
        clearTypingTimer()
        maybeNotifyTail()
        scheduleAutoPlayIfReady()
      }
    }, charIntervalMs)
  }

  function goToIndex(nextIndex: number) {
    if (!beats.value.length) {
      currentIndex.value = 0
      revealedChars.value = 0
      options.onBeatChange?.(null, 0)
      return
    }
    const clamped = Math.min(Math.max(nextIndex, 0), beats.value.length - 1)
    currentIndex.value = clamped
    revealedChars.value = skipTyping.value ? beats.value[clamped]!.text.length : 0
    options.onBeatChange?.(beats.value[clamped] ?? null, clamped)
    startTypewriterForCurrent()
  }

  function syncSource() {
    const live = options.liveSegments?.value
    const useLive = Boolean(currentStreaming.value && live && live.length > 0)
    const raw = useLive ? live! : (options.segments.value || [])
    const roundNum = options.round?.value ?? lastRound
    const nextBeats = normalizeSegmentsToBeats(raw, roundNum)
    const firstId = nextBeats[0]?.id ?? ''
    const isNewRound = roundNum !== lastRound || (Boolean(firstId) && firstId !== lastFirstId && !useLive && beats.value.length > 0 && lastRound !== roundNum)

    const shouldReset =
      beats.value.length === 0 ||
      isNewRound ||
      (nextBeats.length > 0 && firstId !== lastFirstId && !currentStreaming.value && nextBeats.length < beats.value.length)

    lastRound = roundNum
    lastFirstId = firstId
    beats.value = nextBeats

    if (!nextBeats.length) {
      clearTypingTimer()
      clearAutoPlayTimer()
      currentIndex.value = 0
      revealedChars.value = 0
      options.onBeatChange?.(null, 0)
      return
    }

    if (shouldReset) {
      tailNotifiedForKey = ''
      goToIndex(0)
      return
    }

    // Clamp index if array shrunk, otherwise keep current reading position during stream appends.
    if (currentIndex.value >= nextBeats.length) {
      currentIndex.value = nextBeats.length - 1
    }
    const active = nextBeats[currentIndex.value]
    if (active) {
      if (skipTyping.value) {
        revealedChars.value = active.text.length
        maybeNotifyTail()
        scheduleAutoPlayIfReady()
      } else if (revealedChars.value < active.text.length && typingTimer === null) {
        startTypewriterForCurrent()
      } else {
        maybeNotifyTail()
        scheduleAutoPlayIfReady()
      }
    }
  }

  function advance(): boolean {
    if (hideUi.value) {
      hideUi.value = false
      return false
    }
    const beat = currentBeat.value
    if (!beat) return false
    if (isTyping.value) {
      clearTypingTimer()
      revealedChars.value = beat.text.length
      maybeNotifyTail()
      scheduleAutoPlayIfReady()
      return true
    }
    if (currentIndex.value < beats.value.length - 1) {
      goToIndex(currentIndex.value + 1)
      return true
    }
    maybeNotifyTail()
    return false
  }

  function goBack(): boolean {
    if (currentIndex.value <= 0) return false
    goToIndex(currentIndex.value - 1)
    return true
  }

  function jumpToEnd(): void {
    if (!beats.value.length) return
    clearTypingTimer()
    clearAutoPlayTimer()
    const lastIdx = beats.value.length - 1
    currentIndex.value = lastIdx
    revealedChars.value = beats.value[lastIdx]!.text.length
    options.onBeatChange?.(beats.value[lastIdx] ?? null, lastIdx)
    maybeNotifyTail()
  }

  function toggleAutoPlay(): void {
    autoPlay.value = !autoPlay.value
    if (autoPlay.value) {
      scheduleAutoPlayIfReady()
    } else {
      clearAutoPlayTimer()
    }
  }

  function toggleSkipTyping(): void {
    skipTyping.value = !skipTyping.value
    if (skipTyping.value && currentBeat.value) {
      clearTypingTimer()
      revealedChars.value = currentBeat.value.text.length
      maybeNotifyTail()
      scheduleAutoPlayIfReady()
    }
  }

  function setHideUi(next: boolean): void {
    hideUi.value = next
  }

  function toggleHideUi(): void {
    hideUi.value = !hideUi.value
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return
    if (event.key === 'Escape') {
      if (hideUi.value) {
        event.preventDefault()
        hideUi.value = false
      }
      return
    }
    if (isEditableTarget(event.target)) return
    if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault()
      advance()
    }
  }

  watch(
    [
      () => options.segments.value,
      () => options.liveSegments?.value,
      () => options.isStreaming?.value,
      () => options.round?.value,
    ],
    syncSource,
    { immediate: true, deep: true },
  )

  watch(
    () => options.ttsSpeaking?.value,
    (speaking) => {
      if (speaking) {
        clearAutoPlayTimer()
      } else {
        scheduleAutoPlayIfReady()
      }
    },
  )

  if (enableKeyboard) {
    onMounted(() => {
      window.addEventListener('keydown', onKeyDown)
    })
  }

  onBeforeUnmount(() => {
    clearTypingTimer()
    clearAutoPlayTimer()
    if (enableKeyboard) {
      window.removeEventListener('keydown', onKeyDown)
    }
  })

  return {
    beats,
    currentIndex,
    currentBeat,
    revealedChars,
    visibleText,
    isTyping,
    isStreaming: currentStreaming,
    autoPlay,
    skipTyping,
    hideUi,
    isAtTail,
    progressRatio,
    state,
    advance,
    goBack,
    goToIndex,
    jumpToEnd,
    toggleAutoPlay,
    toggleSkipTyping,
    setHideUi,
    toggleHideUi,
  }
}
