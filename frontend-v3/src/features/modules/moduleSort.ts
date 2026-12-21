import type { ModuleMarketItem } from './api'

export type ModuleSortMode = 'recommended' | 'newest' | 'downloads' | 'likes' | 'rating' | 'name'

function publishedTime(item: ModuleMarketItem): number {
  const parsed = Date.parse(item.published_at || '')
  return Number.isFinite(parsed) ? parsed : 0
}

export function sortModuleMarketItems(list: ModuleMarketItem[], mode: ModuleSortMode): ModuleMarketItem[] {
  return [...list].sort((a, b) => {
    if (mode === 'newest') {
      return publishedTime(b) - publishedTime(a) || (b.stats?.downloads_total || 0) - (a.stats?.downloads_total || 0)
    }
    if (mode === 'downloads') return (b.stats?.downloads_total || 0) - (a.stats?.downloads_total || 0)
    if (mode === 'likes') return (b.stats?.likes || 0) - (a.stats?.likes || 0)
    if (mode === 'rating') return (b.stats?.rating_average || b.stars || 0) - (a.stats?.rating_average || a.stars || 0)
    if (mode === 'name') return a.name.localeCompare(b.name)
    const ta = a.trust_level === 'official' ? 2 : a.trust_level === 'verified' ? 1 : 0
    const tb = b.trust_level === 'official' ? 2 : b.trust_level === 'verified' ? 1 : 0
    return tb - ta || (b.stats?.downloads_total || 0) - (a.stats?.downloads_total || 0)
  })
}
