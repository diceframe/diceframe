import type { CheckResult, GameDetail, LogEntry, PlayerSeat } from '@/api/types'
import { stripNarrativeTags } from '@/lib/ruleDisplay'
import {
  actionMatchesLogEntry,
  extractRawLogActions,
  normalizeActionCompareText,
} from './playLoadSync'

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
  const committedActions = lastLog ? extractRawLogActions(lastLog) : []
  const committedTexts = lastLog
    ? new Set(extractActionTexts(lastLog).map(normalizeActionCompareText).filter(Boolean))
    : null
  const matchesCommitted = (item: { user_id?: string; text: string }) =>
    actionMatchesLogEntry(item, committedActions)
    || (!item.user_id && Boolean(committedTexts?.has(normalizeActionCompareText(item.text))))

  // If `lastLogRound > activeRound`, `detail` is strictly older than `log`.
  // When `lastLogRound === activeRound`, it may be either lagging `detail` OR a
  // legitimate steady-state ruleset milestone (`advance_for_public_timeline`), so
  // only suppress actions that already landed in `lastLog`.
  let list = serverList || []
  if (lastLog && lastLogRound > activeRound) {
    list = []
  } else if (lastLog && lastLogRound === activeRound) {
    list = list.filter(sa => !matchesCommitted(sa))
  }

  if (!opt || !opt.text.trim()) return list
  const trimmed = opt.text.trim()
  const dupInServer = list.some(
    sa => (opt.user_id && sa.user_id ? sa.user_id === opt.user_id : sa.text.trim() === trimmed),
  )
  if (dupInServer) return list
  if (opt.round_number != null && lastLog) {
    if (lastLogRound > opt.round_number) return list
    if (opt.round_number < activeRound && lastLogRound >= opt.round_number) return list
    if (lastLogRound === opt.round_number && matchesCommitted(opt)) return list
  } else if (lastLog && lastLogRound >= activeRound && matchesCommitted(opt)) {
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
