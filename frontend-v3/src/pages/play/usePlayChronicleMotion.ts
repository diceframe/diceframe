import { computed, ref, watch, type Ref } from 'vue'
import type { CheckResult, GameDetail, LogEntry, StorySequence } from '@/api/types'
import { useSmoothStream } from '@/composables/useSmoothStream'
import { stripNarrativeTags } from '@/lib/ruleDisplay'

export interface PlayChronicleMotionOptions {
  gameKey: Ref<string | undefined>
  log: Ref<LogEntry[]>
  activeChecks?: Ref<CheckResult[]>
  activeRound?: Ref<number>
  liveNarration: Ref<string | undefined>
  liveStory: Ref<StorySequence | null | undefined>
  gmTextOf: (entry: LogEntry) => string
}

export function resolveActiveRoundChecks(game?: GameDetail | null): CheckResult[] {
  if (!game) return []
  if (Array.isArray(game.round_check_results) && game.round_check_results.length) {
    return game.round_check_results
  }
  const merged: CheckResult[] = []
  const seen = new Set<string>()
  for (const list of [game.pending_luck_decisions, game.pending_push_decisions]) {
    if (!Array.isArray(list)) continue
    for (const chk of list) {
      const id = String(chk.check_id || '')
      if (id && seen.has(id)) continue
      if (id) seen.add(id)
      merged.push(chk)
    }
  }
  return merged
}

export function formatEntryTimestamp(entry: LogEntry): string {
  const raw = (entry as Record<string, unknown>).timestamp || (entry as Record<string, unknown>).created_at
  if (!raw || typeof raw !== 'string') return ''
  const dt = new Date(raw)
  return Number.isNaN(dt.getTime()) ? '' : dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export function isNoiseSystemAction(speaker: string, text: string): boolean {
  const sp = speaker.trim().toLowerCase()
  const tx = text.trim()
  return (sp === 'system' || sp === '__system__') && (tx === '游戏开始' || tx.toLowerCase() === 'game start' || tx === 'start')
}

export function resolveNpcGender(
  npcs: ReadonlyArray<Record<string, unknown>> | undefined,
  speakerName?: string,
  speakerId?: string,
): string {
  const name = String(speakerName || '').trim()
  const id = String(speakerId || '').trim()
  const matched = (npcs || []).find(n => (id && String(n.id || n.npc_id || '').trim() === id) || (name && String(n.name || n.character_name || '').trim() === name))
  return String(matched?.gender || matched?.sex || '')
}

export function resolveRevealRecord(
  checkReveals: Record<string, unknown> | undefined,
  chk: CheckResult,
): { by?: string; at?: string } | null {
  if (!chk.check_id) return null
  const rec = checkReveals?.[chk.check_id]
  if (!rec) return null
  if (typeof rec === 'object') return rec as { by?: string; at?: string }
  return rec === true ? { by: '' } : null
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
    () => [options.activeChecks?.value || [], options.activeRound?.value || 0] as const,
    ([checks, r]) => {
      if (!checks.length) return
      const nextAnimated: Record<string, boolean> = { ...animatedCheckKeys.value }
      let changed = false
      checks.forEach((chk, idx) => {
        const key = checkKeyOf(chk, r, idx)
        if (!seenCheckKeys.has(key)) {
          seenCheckKeys.add(key)
          nextAnimated[key] = true
          changed = true
        }
      })
      if (changed) animatedCheckKeys.value = nextAnimated
    },
    { immediate: true },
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
