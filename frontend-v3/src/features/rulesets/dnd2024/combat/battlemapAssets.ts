import cocHarborUrl from '@/assets/battlemaps/coc_harbor.webp'
import cyberpunkRooftopUrl from '@/assets/battlemaps/cyberpunk_rooftop.webp'
import fantasyBridgeUrl from '@/assets/battlemaps/fantasy_bridge.webp'
import wuxiaCourtyardUrl from '@/assets/battlemaps/wuxia_courtyard.webp'

export const BATTLEMAP_BACKDROPS = {
  fantasy: fantasyBridgeUrl,
  wuxia: wuxiaCourtyardUrl,
  noir: cocHarborUrl,
  cyberpunk: cyberpunkRooftopUrl,
} as const

/**
 * Selects a top-down default battlemap artwork matching the active genre/rule
 * when a tactical scene does not specify its own uploaded/imported backdrop.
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
