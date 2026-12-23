/** Default top-down board backdrops shared by tactical-scene and ruleset UI modules. */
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
