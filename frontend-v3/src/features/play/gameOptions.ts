import type { GameSummary } from '@/api/types'

export interface GameOption {
  value: string
  label: string
}

/** Shared save-picker options: "<world or key> (R<round>)" preserving list order. */
export function buildGameOptions(games: readonly GameSummary[]): GameOption[] {
  return games.map(g => ({ value: g.game_key, label: `${g.world_name || g.game_key} (R${g.round_number || 1})` }))
}
