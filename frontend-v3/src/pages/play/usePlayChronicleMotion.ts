import { computed, ref, watch, type Ref } from 'vue'
import type { CheckResult, LogEntry, StorySequence } from '@/api/types'
import { useSmoothStream } from '@/composables/useSmoothStream'
import { stripNarrativeTags } from '@/lib/ruleDisplay'

export interface PlayChronicleMotionOptions {
  gameKey: Ref<string | undefined>
  log: Ref<LogEntry[]>
  liveNarration: Ref<string | undefined>
  liveStory: Ref<StorySequence | null | undefined>
  gmTextOf: (entry: LogEntry) => string
}

export function checkKeyOf(chk: CheckResult, round: number, idx: number): string {
  return String(chk.check_id || `r${round}-c${idx}-${chk.label || chk.skill || ''}-${chk.roll ?? ''}`)
}

/**
 * Coordinates smooth streaming typewriter pacing, fresh-turn non-streamed reveal,
 * and newly arrived dice check animations without replaying historical turns.
 */
export function usePlayChronicleMotion(options: PlayChronicleMotionOptions) {
  const liveProseTarget = computed(() => stripNarrativeTags(options.liveNarration.value || ''))
  const {
    displayedText: smoothLiveNarration,
    isTyping: isLiveProseTyping,
    flushNow: flushLiveProse,
  } = useSmoothStream(liveProseTarget)

  const liveLastSegText = computed(() => {
    const segs = options.liveStory.value?.segments
    return segs?.length ? String(segs[segs.length - 1]?.text || '') : ''
  })
  const {
    displayedText: smoothLiveSegText,
    isTyping: isLiveSegTyping,
    flushNow: flushLiveSeg,
  } = useSmoothStream(liveLastSegText)

  let logInitialized = false
  let hadLiveStreamInTurn = false
  let seenGameKey = ''
  const seenCheckKeys = new Set<string>()
  const animatedCheckKeys = ref<Record<string, boolean>>({})
  const freshRevealRound = ref<number | null>(null)
  const freshRevealTarget = ref('')
  const {
    displayedText: smoothFreshText,
    isTyping: isFreshTyping,
    flushNow: flushFreshRound,
  } = useSmoothStream(freshRevealTarget)

  function isCheckAnimated(chk: CheckResult, round: number, idx: number): boolean {
    return Boolean(animatedCheckKeys.value[checkKeyOf(chk, round, idx)])
  }

  function activeGmBodyFor(entry: LogEntry, round: number): string {
    if (freshRevealRound.value === round && freshRevealTarget.value && isFreshTyping.value) {
      return smoothFreshText.value
    }
    return options.gmTextOf(entry)
  }

  watch(
    () => [options.liveNarration.value, options.liveStory.value?.segments?.length],
    ([nar, segLen]) => {
      if (nar || segLen) hadLiveStreamInTurn = true
    },
  )

  watch(
    () => [options.gameKey.value, options.log.value] as const,
    ([gk, list]) => {
      if (gk !== seenGameKey) {
        seenGameKey = gk || ''
        logInitialized = false
        seenCheckKeys.clear()
        animatedCheckKeys.value = {}
        freshRevealRound.value = null
        freshRevealTarget.value = ''
        hadLiveStreamInTurn = false
      }
      if (!list.length) return
      if (!logInitialized) {
        list.forEach((entry, idx) => {
          const r = Number(entry.round ?? idx + 1)
          ;(entry.check_results || []).forEach((chk, cIdx) => seenCheckKeys.add(checkKeyOf(chk, r, cIdx)))
        })
        logInitialized = true
        return
      }
      const nextAnimated: Record<string, boolean> = { ...animatedCheckKeys.value }
      let hasNewCheck = false
      list.forEach((entry, idx) => {
        const r = Number(entry.round ?? idx + 1)
        ;(entry.check_results || []).forEach((chk, cIdx) => {
          const key = checkKeyOf(chk, r, cIdx)
          if (!seenCheckKeys.has(key)) {
            seenCheckKeys.add(key)
            nextAnimated[key] = true
            hasNewCheck = true
          }
        })
      })
      if (hasNewCheck) animatedCheckKeys.value = nextAnimated

      const last = list[list.length - 1]
      if (last && !last.story?.segments?.length) {
        const lastRound = Number(last.round ?? list.length)
        const fullText = options.gmTextOf(last)
        if (!hadLiveStreamInTurn && fullText && freshRevealRound.value !== lastRound) {
          freshRevealRound.value = lastRound
          freshRevealTarget.value = fullText
        }
      }
      hadLiveStreamInTurn = false
    },
    { immediate: true },
  )

  return {
    smoothLiveNarration,
    isLiveProseTyping,
    flushLiveProse,
    smoothLiveSegText,
    isLiveSegTyping,
    flushLiveSeg,
    freshRevealRound,
    smoothFreshText,
    isFreshTyping,
    flushFreshRound,
    isCheckAnimated,
    activeGmBodyFor,
  }
}
