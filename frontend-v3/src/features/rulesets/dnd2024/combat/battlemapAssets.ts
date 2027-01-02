import { battlemapGenre } from '@/features/tactical-scene/battlemapGenre'
import { BATTLEMAP_BACKDROPS } from '@/features/tactical-scene/battlemapBackdrops'

export { BATTLEMAP_BACKDROPS }

/**
 * Selects a top-down default battlemap artwork matching the active genre/rule
 * when a tactical scene does not specify its own uploaded/imported backdrop.
 * Kept in the dnd2024 UI module for backwards compatibility and registered as
 * the default battlemap resolver in `registerUi.ts`.
 */
export function defaultBattlemapForRule(ruleId?: string): string {
  return BATTLEMAP_BACKDROPS[battlemapGenre(ruleId)]
}
