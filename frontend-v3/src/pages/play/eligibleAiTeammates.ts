import type { GameDetail, PlayerSeat } from '@/api/types'

export function selectAiTeammates(props: {
  game: GameDetail | null
  isGm: boolean
  players: readonly PlayerSeat[]
  activeUserId: string
}): PlayerSeat[] {
  if (!props.isGm || !props.game?.solo_mode) return []
  const mp = props.game?.multiplayer as Record<string, unknown> | undefined
  const awayIds = new Set(
    Array.isArray(mp?.away_players)
      ? mp.away_players.map((p: unknown) => String((p as Record<string, unknown>)?.user_id || ''))
      : [],
  )
  return props.players.filter((seat) => {
    if (seat.control?.mode !== 'ai' || seat.user_id === props.activeUserId) return false
    const rec = seat as unknown as Record<string, unknown>
    if (rec.away || rec.is_away || (seat.control as Record<string, unknown> | undefined)?.away || awayIds.has(seat.user_id)) return false
    const sheet = seat.character_sheet as Record<string, unknown> | undefined
    if (sheet?.deceased) return false
    const status = String(sheet?.status || seat.status || '')
    if (status === 'downed' || status === 'stable' || status === 'dead' || status === 'unconscious') return false
    if (typeof sheet?.hp === 'number' && Number.isFinite(sheet.hp) && sheet.hp <= 0) return false
    return true
  })
}
