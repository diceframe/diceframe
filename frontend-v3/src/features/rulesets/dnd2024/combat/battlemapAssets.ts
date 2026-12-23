import { BATTLEMAP_BACKDROPS } from '@/features/tactical-scene/battlemapBackdrops'

export { BATTLEMAP_BACKDROPS }

/**
 * Selects a top-down default battlemap artwork matching the active genre/rule
 * when a tactical scene does not specify its own uploaded/imported backdrop.
 * Kept in the dnd2024 UI module for backwards compatibility and registered as
 * the default battlemap resolver in `registerUi.ts`.
 */
export function defaultBattlemapForRule(ruleId?: string): string {
  const key = String(ruleId || '').trim().toLowerCase()
  if (key.includes('wuxia') || key.includes('xianxia') || key.includes('jianghu')) {
    return BATTLEMAP_BACKDROPS.wuxia
  }
  if (key.includes('cyber') || key.includes('scifi') || key.includes('sci_fi') || key.includes('space')) {
    return BATTLEMAP_BACKDROPS.cyberpunk
  }
  if (key.includes('coc') || key.includes('cthulhu') || key.includes('noir') || key.includes('mystery') || key.includes('horror')) {
    return BATTLEMAP_BACKDROPS.noir
  }
  return BATTLEMAP_BACKDROPS.fantasy
}
