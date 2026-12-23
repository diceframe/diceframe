import type { MarketplaceItem, PluginInfo } from '@/api/types'

export type PluginCategory = 'channel' | 'ruleset' | 'content' | 'tool' | 'theme' | 'other'
export type PluginCategoryFilter = 'all' | Exclude<PluginCategory, 'other'>

export function pluginTypeCategory(raw?: string): PluginCategory {
  const s = String(raw || '').toLowerCase()
  if (s.includes('channel') || s.includes('bridge') || s.includes('adapter')) return 'channel'
  if (s.includes('rule')) return 'ruleset'
  if (s.includes('content') || s.includes('pack') || s.includes('module')) return 'content'
  if (s.includes('theme') || s.includes('skin')) return 'theme'
  if (s.includes('tool')) return 'tool'
  return 'other'
}

export function filterInstalledPlugins(
  installed: PluginInfo[],
  search: string,
  category: PluginCategoryFilter,
): PluginInfo[] {
  const q = search.trim().toLowerCase()
  return installed.filter(p => {
    if (String(p.plugin_type || '').toLowerCase() === 'content-pack') return false
    if (category !== 'all' && pluginTypeCategory(p.plugin_type) !== category) return false
    if (!q) return true
    return `${p.name} ${p.id} ${p.description || ''}`.toLowerCase().includes(q)
  })
}

export function filterMarketplacePlugins(
  market: MarketplaceItem[],
  search: string,
  category: PluginCategoryFilter,
): MarketplaceItem[] {
  const q = search.trim().toLowerCase()
  return market.filter(p => {
    const rec = p as unknown as Record<string, unknown>
    const rawType = String(rec.plugin_type || rec.category || '').toLowerCase()
    if (rawType === 'content-pack') return false
    if (category !== 'all' && pluginTypeCategory(rawType) !== category) return false
    if (!q) return true
    return `${p.name || ''} ${p.id} ${p.description || ''}`.toLowerCase().includes(q)
  })
}
