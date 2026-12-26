import { computed, ref, watch, type Ref } from 'vue'
import type { CheckResult, GameDetail, LogEntry, PlayerSeat, StorySequence } from '@/api/types'
import { useSmoothStream } from '@/composables/useSmoothStream'
import { stripNarrativeTags } from '@/lib/ruleDisplay'
import { logSnapshotFingerprint } from './playAdventureHelpers'
import { isTrailingCommittedNarration, isTrailingCommittedStory } from './playLoadSync'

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
}

export function resolveActiveRoundChecks(game?: GameDetail | null, committedLog?: LogEntry[]): CheckResult[] {
  if (!game) return []
  const rawList: CheckResult[] = []
  if (Array.isArray(game.round_check_results) && game.round_check_results.length) {
    rawList.push(...game.round_check_results)
  } else {
    const seen = new Set<string>()
    for (const list of [game.pending_luck_decisions, game.pending_push_decisions]) {
      if (!Array.isArray(list)) continue
      for (const chk of list) {
        const id = String(chk.check_id || '')
        if (id && seen.has(id)) continue
        if (id) seen.add(id)
        rawList.push(chk)
      }
    }
  }
  if (!rawList.length || !committedLog?.length) return rawList

  // Deduplicate against checks that have already landed in the committed log so
  // a live check card never renders simultaneously with its committed counterpart.
  const committedKeys = new Set<string>()
  const recentLog = committedLog.slice(-3)
  for (const entry of recentLog) {
    for (const chk of entry.check_results || []) {
      committedKeys.add(canonicalCheckKey(chk))
    }
  }
  return rawList.filter(chk => !committedKeys.has(canonicalCheckKey(chk)))
}

export function mergePendingRoundActions(
  serverList: Array<{ user_id: string; character_name?: string; text: string; revision_count?: number }> | undefined,
  opt: { user_id: string; character_name?: string; text: string; round_number?: number } | null | undefined,
  log: LogEntry[],
  activeRound: number,
  extractActionTexts: (entry: LogEntry) => string[],
): Array<{ user_id: string; character_name?: string; text: string; revision_count?: number }> {
  const lastLog = log.length ? log[log.length - 1] : null
  const lastLogRound = lastLog ? Number(lastLog.round ?? log.length) : -1
  // In steady state the server opens `round_number = lastLogRound + 1` right
  // after committing `lastLog`. If `lastLogRound >= activeRound`, `detail` is
  // lagging behind `log` and its `submitted_actions` belong to the already-
  // committed round — suppress them so they never duplicate below GM narration.
  const detailLagsCommittedLog = Boolean(lastLog && lastLogRound >= activeRound)
  const list = detailLagsCommittedLog ? [] : (serverList || [])

  if (!opt || !opt.text.trim()) return list
  const trimmed = opt.text.trim()
  const dupInServer = list.some(sa => (opt.user_id && sa.user_id === opt.user_id) || sa.text.trim() === trimmed)
  if (dupInServer) return list
  if (opt.round_number != null && lastLog && lastLogRound >= opt.round_number) {
    return list
  }
  if (detailLagsCommittedLog && lastLog && extractActionTexts(lastLog).includes(trimmed)) {
    return list
  }
  return [...list, { ...opt, revision_count: 0 }]
}

export function normalizeChronicleActions(
  entry: LogEntry,
  players: PlayerSeat[] | undefined,
  fallbackPlayerLabel: string,
): Array<{ uid: string; speaker: string; text: string }> {
  const resolveLabel = (rawSpeaker: string): string => {
    const trimmed = rawSpeaker.trim()
    if (!trimmed) return fallbackPlayerLabel
    const matched = (players || []).find(p => p.user_id === trimmed || p.character_name === trimmed || p.name === trimmed)
    return String(matched?.character_name || matched?.name || trimmed)
  }
  const raw = entry.player_actions ?? entry.actions
  if (!raw) return []
  if (typeof raw === 'string') return raw.trim() ? [{ uid: '', speaker: fallbackPlayerLabel, text: raw }] : []
  if (Array.isArray(raw)) {
    return raw
      .map((item) => {
        if (typeof item === 'string') {
          return { uid: '', speaker: fallbackPlayerLabel, text: item, noise: false }
        }
        const obj = item as Record<string, unknown>
        const rawUid = String(obj.user_id || obj.speaker || '')
        const uid = String(obj.user_id || obj.speaker || obj.character_name || '')
        const text = String(obj.text || obj.action || obj.content || '')
        return {
          uid,
          speaker: resolveLabel(String(obj.character_name || obj.speaker || obj.user_id || fallbackPlayerLabel)),
          text,
          noise: isSystemStartAction(entry, rawUid, text),
        }
      })
      .filter(a => a.text.trim() && !a.noise)
      .map(({ uid, speaker, text }) => ({ uid, speaker, text }))
  }
  if (typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>)
      .map(([k, v]) => {
        if (typeof v === 'string') {
          return {
            uid: k,
            speaker: resolveLabel(k),
            text: v,
            noise: isSystemStartAction(entry, k, v),
          }
        }
        const obj = (v || {}) as Record<string, unknown>
        const rawUid = String(obj.user_id || k)
        const text = String(obj.text || obj.action || obj.content || '')
        return {
          uid: rawUid,
          speaker: resolveLabel(String(obj.character_name || obj.speaker || k)),
          text,
          noise: isSystemStartAction(entry, rawUid, text),
        }
      })
      .filter(a => a.text.trim() && !a.noise)
      .map(({ uid, speaker, text }) => ({ uid, speaker, text }))
  }
  return []
}

export function extractGmText(entry: LogEntry): string {
  const swipes = entry.swipes || []
  const idx = Number(entry.current_swipe ?? 0)
  let raw = String(entry.gm_response || '')
  if (swipes.length && swipes[idx]) {
    const sw = swipes[idx]
    if (typeof sw === 'string') raw = sw
    else if (sw && typeof sw === 'object') raw = String(sw.gm_response || sw.text || entry.gm_response || '')
  }
  return stripNarrativeTags(raw)
}

export function entrySwipeCount(entry: LogEntry): number {
  return Array.isArray(entry.swipes) ? entry.swipes.length : 0
}

export function entrySwipeIndex(entry: LogEntry): number {
  return Number(entry.current_swipe ?? 0)
}

export function formatEntryTimestamp(entry: LogEntry): string {
  const raw = (entry as Record<string, unknown>).timestamp || (entry as Record<string, unknown>).created_at
  if (!raw || typeof raw !== 'string') return ''
  const dt = new Date(raw)
  return Number.isNaN(dt.getTime()) ? '' : dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

const LEGACY_START_LABELS = new Set(['游戏开始', 'game start', 'start', 'ゲーム開始', 'spielbeginn'])

/**
 * The server records the opening round with a system-authored action
 * (`user_id: "system"`) on the round-0 entry whose text is the localized start
 * label. Prefer that structure over matching Chinese/English strings; the
 * label set only remains as a fallback for older saves without round 0.
 */
export function isSystemStartAction(
  entry: Pick<LogEntry, 'round'>,
  rawUserId: string,
  text: string,
): boolean {
  const id = rawUserId.trim().toLowerCase()
  if (id !== 'system' && id !== '__system__') return false
  if (Number(entry.round) === 0) return true
  return LEGACY_START_LABELS.has(text.trim().toLowerCase())
}

export function isNoiseSystemAction(speaker: string, text: string): boolean {
  return isSystemStartAction({}, speaker, text)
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

/**
 * Round-independent stable identity for a check so that moving from the live
 * active-round slot into the committed round log never looks like a brand-new check.
 */
export function canonicalCheckKey(chk: CheckResult, fallbackIdx = 0): string {
  if (chk.check_id) return String(chk.check_id)
  return `sig:${chk.actor_uid || chk.actor_name || ''}:${chk.label || chk.skill || chk.attribute || ''}:${chk.dice || ''}:${chk.roll ?? ''}:${chk.total ?? ''}:${fallbackIdx}`
}

export function checkKeyOf(chk: CheckResult, _round: number, idx: number): string {
  return canonicalCheckKey(chk, idx)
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
    if (options.gameState?.value === 'active_judgment') return true
    if (
      busyStartFingerprint.value !== null
      && lastLogFingerprint.value
      && lastLogFingerprint.value !== busyStartFingerprint.value
    ) {
      return false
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
    () => [options.liveNarration.value, options.liveStory.value?.segments?.length],
    ([nar, segLen]) => {
      if (nar || segLen) hadLiveStreamInTurn = true
    },
    { flush: 'sync' },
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

      // Handle rollback cleanly: lower lastKnownRound without re-animating historical entries.
      if (lastRound < lastKnownRound) {
        lastKnownRound = lastRound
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
