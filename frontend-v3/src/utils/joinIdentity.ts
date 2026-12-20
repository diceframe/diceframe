import type { GameDetail } from '@/api/types'

interface RosterMember {
  user_id?: string
}

interface MultiplayerRoster {
  ready_players?: RosterMember[]
  waiting_players?: RosterMember[]
  away_players?: RosterMember[]
}

/**
 * Determine whether a locally cached player uid is still an active member of this game.
 * Mirrors frontend-v2/src/utils/joinIdentity.ts.
 */
export function isStoredPlayerMember(detail: GameDetail | Partial<GameDetail> | null | undefined, uid: string): boolean {
  if (!uid || !detail) return false
  const rec = detail as Record<string, unknown>
  const viewer = rec.viewer as { kind?: string; uid?: string } | undefined
  if (viewer && typeof viewer === 'object') {
    return viewer.kind === 'seat' && viewer.uid === uid
  }
  const m = detail.multiplayer as MultiplayerRoster | undefined
  const members = [
    ...(m?.ready_players ?? []),
    ...(m?.waiting_players ?? []),
    ...(m?.away_players ?? []),
  ]
  return members.some(player => player.user_id === uid)
}
