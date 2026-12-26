import { computed, ref, watch, type Ref } from 'vue'
import type { CheckResult, LogEntry, StorySequence } from '@/api/types'
import { useSmoothStream } from '@/composables/useSmoothStream'
import { stripNarrativeTags } from '@/lib/ruleDisplay'
import { logSnapshotFingerprint } from './playAdventureHelpers'
import {
  isTrailingCommittedNarration,
  isTrailingCommittedStory,
  latestCommittedLogRound,
} from './playLoadSync'
import { canonicalCheckKey } from './playChronicleProjection'

export {
  canonicalCheckKey,
  checkKeyOf,
  entrySwipeCount,
  entrySwipeIndex,
  extractGmText,
  formatEntryTimestamp,
  isNoiseSystemAction,
  isSystemStartAction,
  mergePendingRoundActions,
  normalizeChronicleActions,
  resolveActiveRoundChecks,
  resolveNpcGender,
  resolveRevealRecord,
} from './playChronicleProjection'

export interface PlayChronicleMotionOptions {
  gameKey: Ref<string | undefined>
  log: Ref<LogEntry[]>
  activeChecks?: Ref<CheckResult[]>
  activeRound?: Ref<number>
  busy?: Ref<boolean | undefined>
  gameState?: Ref<string | undefined>
  liveNarration: Ref<string | undefined>
  liveStory: Ref<StorySequence | null | undefined>
  gmTextOf: (entry: LogEntry) => string
  onDropTrailingLive?: () => void
}

/**
 * Coordinates smooth streaming typewriter pacing, fresh-turn non-streamed reveal,
 * and once-only dice check animations without replaying historical turns or
 * re-rolling checks when they transition from active round to committed log.
 */
export function usePlayChronicleMotion(options: PlayChronicleMotionOptions) {
  let logInitialized = false
  let lastKnownRound = -1
  let hadLiveStreamInTurn = Boolean(options.liveNarration.value || options.liveStory.value?.segments?.length)
  let seenGameKey = options.gameKey.value || ''
  const lastLogCommitAt = ref(0)
  const lastLogFingerprint = ref('')
  const busyStartFingerprint = ref<string | null>(null)
  const settledFromLiveRounds = ref<Record<number, boolean>>({})
  const seenCheckKeys = new Set<string>()
  const playedInLiveKeys = new Set<string>()
  const liveAnimatedKeys = ref<Record<string, boolean>>({})
  const logAnimatedKeys = ref<Record<string, boolean>>({})
  const freshRevealRound = ref<number | null>(null)
  const freshRevealTarget = ref('')

  const effectiveLiveStory = computed<StorySequence | null>(() => {
    const story = options.liveStory.value || null
    if (!story) return null
    if (isTrailingCommittedStory(story, options.log.value, options.gameState?.value)) {
      return null
    }
    return story
  })

  const effectiveLiveNarration = computed(() => {
    const raw = options.liveNarration.value || ''
    if (!raw) return ''
    if (
      !effectiveLiveStory.value
      && isTrailingCommittedNarration(
        raw,
        options.log.value,
        options.gameState?.value,
        options.busy?.value,
        lastLogCommitAt.value,
        Date.now(),
        options.gmTextOf,
      )
    ) {
      return ''
    }
    return raw
  })

  const showLiveThinking = computed(() => {
    if (!options.busy?.value) return false
    if (
      busyStartFingerprint.value !== null
      && lastLogFingerprint.value
      && lastLogFingerprint.value !== busyStartFingerprint.value
    ) {
      const lastLogRound = latestCommittedLogRound(options.log.value)
      const activeRound = Number(options.activeRound?.value || 0)
      return options.gameState?.value === 'active_judgment' && activeRound > lastLogRound
    }
    return true
  })

  const liveProseTarget = computed(() => stripNarrativeTags(effectiveLiveNarration.value))
  const {
    displayedText: smoothLiveNarration,
    isTyping: isLiveProseTyping,
    flushNow: flushLiveProse,
  } = useSmoothStream(liveProseTarget)

  const liveLastSeg = computed(() => {
    const segs = effectiveLiveStory.value?.segments
    return segs?.length ? segs[segs.length - 1] : null
  })
  // Key by segment slot + kind rather than volatile `seg.id` so `story_sync`
  // finalizing speaker/segment IDs never resets or re-types the active bubble.
  const liveLastSegKey = computed(() => {
    const segs = effectiveLiveStory.value?.segments
    if (!segs?.length) return ''
    const seg = segs[segs.length - 1]
    return `${segs.length - 1}:${seg?.kind || ''}`
  })
  const liveLastSegText = computed(() => String(liveLastSeg.value?.text || ''))
  const {
    displayedText: smoothLiveSegText,
    isTyping: isLiveSegTyping,
    flushNow: flushLiveSeg,
  } = useSmoothStream(liveLastSegText, liveLastSegKey)

  const {
    displayedText: smoothFreshText,
    isTyping: isFreshTyping,
    flushNow: flushFreshRound,
  } = useSmoothStream(freshRevealTarget, freshRevealRound)

  function isLiveCheckAnimated(chk: CheckResult, idx: number): boolean {
    return Boolean(liveAnimatedKeys.value[canonicalCheckKey(chk, idx)])
  }

  function isCheckAnimated(chk: CheckResult, _round: number, idx: number): boolean {
    const key = canonicalCheckKey(chk, idx)
    if (playedInLiveKeys.has(key)) return false
    return Boolean(logAnimatedKeys.value[key])
  }

  function isRoundSettledFromLive(round: number): boolean {
    return Boolean(settledFromLiveRounds.value[round])
  }

  function activeGmBodyFor(entry: LogEntry, round: number): string {
    if (freshRevealRound.value === round && freshRevealTarget.value && isFreshTyping.value) {
      return smoothFreshText.value
    }
    return options.gmTextOf(entry)
  }

  function resetAllForGame(gk: string) {
    seenGameKey = gk
    logInitialized = false
    lastKnownRound = -1
    lastLogCommitAt.value = 0
    lastLogFingerprint.value = ''
    busyStartFingerprint.value = options.busy?.value ? logSnapshotFingerprint(options.log.value) : null
    settledFromLiveRounds.value = {}
    seenCheckKeys.clear()
    playedInLiveKeys.clear()
    liveAnimatedKeys.value = {}
    logAnimatedKeys.value = {}
    freshRevealRound.value = null
    freshRevealTarget.value = ''
    hadLiveStreamInTurn = Boolean(options.liveNarration.value || options.liveStory.value?.segments?.length)
  }

  watch(
    () => Boolean(options.busy?.value),
    (isBusy, wasBusy) => {
      if (isBusy && !wasBusy) {
        busyStartFingerprint.value = logSnapshotFingerprint(options.log.value)
      } else if (!isBusy) {
        busyStartFingerprint.value = null
      }
    },
    { immediate: true, flush: 'sync' },
  )

  watch(
    () => [
      options.liveNarration.value,
      options.liveStory.value,
      options.log.value,
      options.gameState?.value,
      options.busy?.value,
    ] as const,
    ([nar, story, list, gameState, isBusy]) => {
      const trailingStory = isTrailingCommittedStory(story, list, gameState)
      const trailingNarration = !story && isTrailingCommittedNarration(
        nar, list, gameState, isBusy, lastLogCommitAt.value, Date.now(), options.gmTextOf,
      )
      if (trailingStory || trailingNarration) {
        options.onDropTrailingLive?.()
      }
    },
  )

  watch(
    () => [effectiveLiveNarration.value, effectiveLiveStory.value?.segments?.length],
    ([nar, segLen]) => {
      if (nar || segLen) hadLiveStreamInTurn = true
    },
  )

  watch(
    () => options.activeChecks?.value || [],
    (checks) => {
      if (!checks.length) return
      const nextLive: Record<string, boolean> = { ...liveAnimatedKeys.value }
      let changed = false
      checks.forEach((chk, idx) => {
        const key = canonicalCheckKey(chk, idx)
        if (!seenCheckKeys.has(key)) {
          seenCheckKeys.add(key)
          playedInLiveKeys.add(key)
          nextLive[key] = true
          changed = true
        }
      })
      if (changed) liveAnimatedKeys.value = nextLive
    },
    { immediate: true },
  )

  watch(
    () => [options.gameKey.value, options.log.value] as const,
    ([gk, list]) => {
      if ((gk || '') !== seenGameKey) {
        resetAllForGame(gk || '')
      }
      const nextFingerprint = logSnapshotFingerprint(list)
      if (!list.length) {
        lastLogFingerprint.value = nextFingerprint
        if (!logInitialized) {
          lastKnownRound = -1
          logInitialized = true
        }
        return
      }
      const last = list[list.length - 1]
      const lastRound = Number(last?.round ?? list.length)

      if (!logInitialized) {
        list.forEach((entry) => {
          ;(entry.check_results || []).forEach((chk, cIdx) => {
            seenCheckKeys.add(canonicalCheckKey(chk, cIdx))
          })
        })
        lastKnownRound = lastRound
        lastLogFingerprint.value = nextFingerprint
        logInitialized = true
        return
      }

      if (nextFingerprint !== lastLogFingerprint.value) {
        lastLogCommitAt.value = Date.now()
        lastLogFingerprint.value = nextFingerprint
      }

      // Handle rollback cleanly: lower lastKnownRound and prune rolled-back live markers.
      if (lastRound < lastKnownRound) {
        lastKnownRound = lastRound
        const pruned: Record<number, boolean> = {}
        for (const [key, val] of Object.entries(settledFromLiveRounds.value)) {
          if (Number(key) <= lastRound) pruned[Number(key)] = val
        }
        settledFromLiveRounds.value = pruned
        freshRevealRound.value = null
        freshRevealTarget.value = ''
        hadLiveStreamInTurn = false
        return
      }

      const nextLogAnimated: Record<string, boolean> = { ...logAnimatedKeys.value }
      let hasNewLogCheck = false
      list.forEach((entry) => {
        ;(entry.check_results || []).forEach((chk, cIdx) => {
          const key = canonicalCheckKey(chk, cIdx)
          if (!seenCheckKeys.has(key)) {
            seenCheckKeys.add(key)
            nextLogAnimated[key] = true
            hasNewLogCheck = true
          }
        })
      })
      if (hasNewLogCheck) logAnimatedKeys.value = nextLogAnimated

      // Only reveal freshly committed rounds (strictly newer than lastKnownRound)
      // and never re-typewrite a round that was already streamed live via SSE.
      if (lastRound > lastKnownRound) {
        lastKnownRound = lastRound
        const hadLiveChecks = Boolean(
          last?.check_results?.some((chk, cIdx) => playedInLiveKeys.has(canonicalCheckKey(chk, cIdx))),
        )
        if (hadLiveStreamInTurn || hadLiveChecks) {
          settledFromLiveRounds.value = { ...settledFromLiveRounds.value, [lastRound]: true }
        }
        if (last && !last.story?.segments?.length) {
          const fullText = options.gmTextOf(last)
          if (!hadLiveStreamInTurn && fullText && freshRevealRound.value !== lastRound) {
            freshRevealRound.value = lastRound
            freshRevealTarget.value = fullText
          }
        }
        hadLiveStreamInTurn = false
      }
    },
    { immediate: true },
  )

  return {
    effectiveLiveNarration,
    effectiveLiveStory,
    showLiveThinking,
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
    isLiveCheckAnimated,
    isCheckAnimated,
    isRoundSettledFromLive,
    activeGmBodyFor,
  }
}
