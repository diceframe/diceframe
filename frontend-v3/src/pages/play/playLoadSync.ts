import type { GameDetail, LogEntry, StorySequence } from '@/api/types'
import { stripNarrativeTags } from '@/lib/ruleDisplay'

export type PlaySyncDomain = 'detail' | 'players' | 'log' | 'private'

export interface DomainSeqTracker {
  issued: Record<PlaySyncDomain, number>
  applied: Record<PlaySyncDomain, number>
}

export function createDomainSeqTracker(): DomainSeqTracker {
  return {
    issued: { detail: 0, players: 0, log: 0, private: 0 },
    applied: { detail: 0, players: 0, log: 0, private: 0 },
  }
}

export function issueDomainSeq(tracker: DomainSeqTracker, domain: PlaySyncDomain): number {
  tracker.issued[domain] += 1
  return tracker.issued[domain]
}

export function canApplyDomainSeq(tracker: DomainSeqTracker, domain: PlaySyncDomain, seq: number): boolean {
  return seq > 0 && seq > tracker.applied[domain]
}

export function markDomainApplied(tracker: DomainSeqTracker, domain: PlaySyncDomain, seq: number): void {
  if (seq > tracker.applied[domain]) tracker.applied[domain] = seq
}

export function invalidateDomainTracker(tracker: DomainSeqTracker): void {
  for (const domain of ['detail', 'players', 'log', 'private'] as const) {
    tracker.issued[domain] += 1
    tracker.applied[domain] = tracker.issued[domain]
  }
}

export function latestCommittedLogRound(entries: readonly LogEntry[]): number {
  if (!entries.length) return -1
  const last = entries[entries.length - 1]
  return Number(last?.round ?? entries.length)
}

/**
 * Resolves the active narrative round number consistently even when a fresh or
 * reset game still has `round_number === 0` alongside an opening `round: 0` log.
 */
export function resolveActiveRoundNumber(
  game: GameDetail | null | undefined,
  log: readonly LogEntry[],
): number {
  const explicit = Number(game?.round_number || 0)
  if (explicit > 0) return explicit
  const lastRound = latestCommittedLogRound(log)
  return lastRound >= 0 ? Math.max(1, lastRound + 1) : 1
}

/**
 * Strip the server-appended `(系统掷骰: ...)` suffix so pre-roll action text in
 * `submitted_actions` still matches its post-roll counterpart in `log`.
 */
export function normalizeActionCompareText(raw: string): string {
  return raw
    .split('\n')
    .filter(line => !(line.startsWith('(系统掷骰:') && line.endsWith(')')))
    .join('\n')
    .trim()
}

export function extractRawLogActions(entry: LogEntry | null | undefined): Array<{ uid: string; text: string }> {
  if (!entry) return []
  const raw = entry.player_actions ?? entry.actions
  if (!raw) return []
  if (typeof raw === 'string') {
    const trimmed = normalizeActionCompareText(raw)
    return trimmed ? [{ uid: '', text: trimmed }] : []
  }
  if (Array.isArray(raw)) {
    return raw
      .map((item) => {
        if (typeof item === 'string') return { uid: '', text: normalizeActionCompareText(item) }
        const obj = item as Record<string, unknown>
        return {
          uid: String(obj.user_id || obj.speaker || ''),
          text: normalizeActionCompareText(String(obj.text || obj.action || obj.content || '')),
        }
      })
      .filter(item => Boolean(item.text))
  }
  if (typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>)
      .map(([k, v]) => {
        if (typeof v === 'string') return { uid: k, text: normalizeActionCompareText(v) }
        const obj = (v || {}) as Record<string, unknown>
        return {
          uid: String(obj.user_id || k),
          text: normalizeActionCompareText(String(obj.text || obj.action || obj.content || '')),
        }
      })
      .filter(item => Boolean(item.text))
  }
  return []
}

export function actionMatchesLogEntry(
  action: { user_id?: string; text: string },
  committedActions: ReadonlyArray<{ uid: string; text: string }>,
): boolean {
  const normText = normalizeActionCompareText(action.text)
  if (!normText || !committedActions.length) return false
  const actorUid = String(action.user_id || '')
  return committedActions.some((item) => {
    if (actorUid && item.uid && item.uid !== actorUid) return false
    return item.text === normText
  })
}

/**
 * Returns true when an incoming `detail` snapshot has crossed a round boundary
 * (advanced, rolled back, or exited `active_judgment`) ahead of the available
 * `log` snapshot so `PlayPage` fetches `log` before committing `game.value`.
 */
export function detailNeedsPairedLogSync(
  prevGame: GameDetail | null,
  nextDetail: GameDetail,
  availableLog: readonly LogEntry[],
  logWasFetched: boolean,
): boolean {
  const prevRound = Number(prevGame?.round_number || 0)
  const nextRound = Number(nextDetail.round_number || 0)
  const lastLogRound = latestCommittedLogRound(availableLog)

  if (prevRound > 0 && nextRound > prevRound && lastLogRound < nextRound - 1) {
    return true
  }
  if (prevRound > 0 && nextRound < prevRound && (!logWasFetched || lastLogRound >= nextRound)) {
    return true
  }
  if (!logWasFetched && prevGame?.state === 'active_judgment' && nextDetail.state !== 'active_judgment') {
    return true
  }
  return false
}

/**
 * Returns true when the committed `log` has advanced ahead of `detail`.
 *
 * Note: authoritative ruleset timeline milestones (`advance_for_public_timeline`)
 * legitimately leave `detail.round_number === lastLogRound` in steady state
 * (`active_action`, no active checks/submitted-action overlap), so `===` only
 * counts as lagging when `detail` still holds active-round artifacts from that
 * committed round.
 */
export function logAdvancedAheadOfDetail(
  detail: GameDetail | null,
  committedLog: readonly LogEntry[],
): boolean {
  if (!detail || !committedLog.length) return false
  const detailRound = Number(detail.round_number || 0)
  if (detailRound <= 0) return false
  const lastLogRound = latestCommittedLogRound(committedLog)
  if (lastLogRound > detailRound) return true
  if (lastLogRound < detailRound) return false
  if (detail.state === 'active_judgment') return true
  if (Array.isArray(detail.round_check_results) && detail.round_check_results.length > 0) return true
  if (detail.pending_player_roll) return true
  const submitted = detail.multiplayer?.submitted_actions || []
  if (!submitted.length) return false
  const committedActions = extractRawLogActions(committedLog[committedLog.length - 1])
  return submitted.some(sa => actionMatchesLogEntry(sa, committedActions))
}

export function isSameStorySequence(
  a: StorySequence | null | undefined,
  b: StorySequence | null | undefined,
): boolean {
  const segsA = a?.segments
  const segsB = b?.segments
  if (!Array.isArray(segsA) || !Array.isArray(segsB) || !segsA.length || segsA.length !== segsB.length) {
    return false
  }
  for (let i = 0; i < segsA.length; i += 1) {
    const left = segsA[i]
    const right = segsB[i]
    if (!left || !right) return false
    if (left.kind !== right.kind) return false
    if (String(left.text || '').trim() !== String(right.text || '').trim()) return false
    if (String(left.speaker_name || '').trim() !== String(right.speaker_name || '').trim()) return false
  }
  return true
}

/**
 * Detects buffered SSE / P2P `narration_delta` or `story_update` frames that
 * belong to the round just committed into `log` (arriving milliseconds after
 * `POST /action`'s HTTP response already refreshed the log).
 */
export function isTrailingCommittedStory(
  liveStory: StorySequence | null | undefined,
  committedLog: readonly LogEntry[],
  gameState: string | undefined,
): boolean {
  if (!liveStory?.segments?.length || !committedLog.length) return false
  if (gameState === 'active_judgment') return false
  const last = committedLog[committedLog.length - 1]
  return isSameStorySequence(liveStory, last?.story)
}

export function isTrailingCommittedNarration(
  liveNarration: string | undefined,
  committedLog: readonly LogEntry[],
  gameState: string | undefined,
  busy: boolean | undefined,
  lastCommittedAt: number,
  now: number,
  gmTextOf: (entry: LogEntry) => string,
): boolean {
  const trimmed = stripNarrativeTags(liveNarration || '').trim()
  if (!trimmed || !committedLog.length) return false
  if (busy || gameState === 'active_judgment') return false
  if (lastCommittedAt <= 0 || now - lastCommittedAt > 2500) return false
  const last = committedLog[committedLog.length - 1]
  if (!last) return false
  const lastGmText = gmTextOf(last).trim()
  if (!lastGmText) return false
  if (trimmed === lastGmText) return true
  if (trimmed.length < 4) return false
  const tailWindow = lastGmText.slice(-Math.max(400, trimmed.length + 64))
  return tailWindow.includes(trimmed)
}
