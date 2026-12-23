import type { CharacterPortrait, LogEntry, PlayerSeat } from '@/api/types'

export function findChroniclePlayer(players: PlayerSeat[] | undefined, rawKey: string): PlayerSeat | undefined {
  const k = rawKey.trim()
  if (!k) return undefined
  return (players || []).find(p => p.user_id === k || p.character_name === k || p.name === k)
}

export function resolveChroniclePortrait(players: PlayerSeat[] | undefined, rawKey: string): CharacterPortrait | null {
  const matched = findChroniclePlayer(players, rawKey)
  if (!matched) return null
  return ((matched as unknown as Record<string, unknown>).portrait as CharacterPortrait | undefined)
    || matched.character_sheet?.portrait
    || null
}

export function chronicleRoundNumber(entry: Pick<LogEntry, 'round'>, idx: number, hiddenCount: number): number {
  return Number(entry.round ?? (hiddenCount + idx + 1))
}
