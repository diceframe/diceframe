import type { TownSaveData } from '../types'

export interface ArtPackPortraitsDeps {
  activeTownState: { value: TownSaveData | null }
}

export function createArtPackPortraits(deps: ArtPackPortraitsDeps) {
  const portraitPackCache = new Map<string, Record<string, string>>()

  function applyCachedPortraits(town: TownSaveData | null) {
    if (!town) return
    const map = portraitPackCache.get(town.themeId || 'mistbrook')
    if (!map) return
    for (const npc of town.npcs) {
      const url = map[npc.id]
      if (url && !npc.avatarUrl) npc.avatarUrl = url
    }
  }

  async function hydrateArtPackPortraits(themeId: string) {
    // Original hd21 world packs embed exact bust portraits directly in world state
    if (
      themeId === 'qingyun'
      || themeId === 'mistbrook'
      || themeId === 'snow_village'
      || themeId === 'tropical_island'
    ) {
      return
    }
    if (portraitPackCache.has(themeId)) {
      applyCachedPortraits(deps.activeTownState.value)
      return
    }
    try {
      const resp = await fetch(`/shared-assets/town-assets/${encodeURIComponent(themeId)}/manifest.json`)
      if (!resp.ok) return
      const manifest = (await resp.json()) as { slots?: Record<string, string> }
      const map: Record<string, string> = {}
      for (const [slotKey, url] of Object.entries(manifest.slots ?? {})) {
        if (slotKey.startsWith('portrait:')) {
          map[slotKey.slice('portrait:'.length)] = url
        }
      }
      portraitPackCache.set(themeId, map)
      applyCachedPortraits(deps.activeTownState.value)
    } catch {
      // Optional pack not present
    }
  }

  return { applyCachedPortraits, hydrateArtPackPortraits }
}
