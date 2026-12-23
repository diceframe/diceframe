import { describe, expect, it } from 'vitest'
import type { MarketplaceItem, PluginInfo } from '@/api/types'
import {
  filterInstalledPlugins,
  filterMarketplacePlugins,
  pluginTypeCategory,
} from '../pluginCatalog'

describe('pluginCatalog', () => {
  it('maps raw plugin types to user-facing categories', () => {
    expect(pluginTypeCategory('diceframe.channel.napcat')).toBe('channel')
    expect(pluginTypeCategory('ruleset')).toBe('ruleset')
    expect(pluginTypeCategory('content-pack')).toBe('content')
    expect(pluginTypeCategory('ui-theme')).toBe('theme')
    expect(pluginTypeCategory('tool-runner')).toBe('tool')
    expect(pluginTypeCategory('')).toBe('other')
  })

  it('filters installed plugins by category and search while excluding content packs', () => {
    const installed = [
      { id: 'a', name: 'Alpha Rules', plugin_type: 'ruleset', description: 'RPG rules' },
      { id: 'b', name: 'Beta Theme', plugin_type: 'theme', description: 'skin' },
      { id: 'c', name: 'Pack', plugin_type: 'content-pack', description: 'alpha' },
    ] satisfies PluginInfo[]

    expect(filterInstalledPlugins(installed, '', 'all').map(p => p.id)).toEqual(['a', 'b'])
    expect(filterInstalledPlugins(installed, 'alpha', 'all').map(p => p.id)).toEqual(['a'])
    expect(filterInstalledPlugins(installed, '', 'theme').map(p => p.id)).toEqual(['b'])
  })

  it('filters marketplace items by fallback category field and search', () => {
    const market: MarketplaceItem[] = [
      { id: 'm1', name: 'Rule Pack', category: 'ruleset', description: 'tarot' },
      { id: 'm2', name: 'Theme', plugin_type: 'theme', description: 'dark' },
      { id: 'm3', name: 'Skip', plugin_type: 'content-pack', description: 'tarot' },
    ]

    expect(filterMarketplacePlugins(market, '', 'all').map(i => i.id)).toEqual(['m1', 'm2'])
    expect(filterMarketplacePlugins(market, 'tarot', 'all').map(i => i.id)).toEqual(['m1'])
    expect(filterMarketplacePlugins(market, '', 'ruleset').map(i => i.id)).toEqual(['m1'])
  })
})
