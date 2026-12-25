import { describe, expect, it } from 'vitest'
import type { ModuleMarketItem } from '../api'
import { languageAffinityScore, pickHotShelfItems, sortModuleMarketItems } from '../moduleSort'

function item(
  id: string,
  published_at?: string,
  downloads = 0,
  extra: Partial<ModuleMarketItem> = {},
): ModuleMarketItem {
  return {
    id,
    name: id,
    version: '1.0.0',
    description: '',
    published_at,
    stats: { downloads_total: downloads },
    ...extra,
  }
}

describe('sortModuleMarketItems', () => {
  it('sorts by newest release date and falls back to downloads', () => {
    const list = [
      item('old', '2026-01-01T00:00:00Z', 100),
      item('new', '2026-12-01T00:00:00Z', 1),
      item('missing', undefined, 50),
    ]
    expect(sortModuleMarketItems(list, 'newest').map(i => i.id)).toEqual(['new', 'old', 'missing'])
    expect(sortModuleMarketItems(list, 'downloads').map(i => i.id)).toEqual(['old', 'missing', 'new'])
  })

  it('prioritizes preferred UI language in recommended sort with BCP-47 family fallback', () => {
    expect(languageAffinityScore(['zh-CN'], 'zh-CN')).toBe(3)
    expect(languageAffinityScore(['zh-TW'], 'zh-CN')).toBe(2)
    expect(languageAffinityScore([], 'zh-CN')).toBe(1)
    expect(languageAffinityScore(['en'], 'zh-CN')).toBe(0)

    const list = [
      item('en-official', '2026-10-01T00:00:00Z', 500, { trust_level: 'official', languages: ['en'] }),
      item('zh-pack', '2026-09-01T00:00:00Z', 20, { languages: ['zh-CN'] }),
      item('universal', '2026-08-01T00:00:00Z', 300, { languages: [] }),
    ]
    expect(sortModuleMarketItems(list, 'recommended', 'zh-CN').map(i => i.id)).toEqual([
      'zh-pack', 'universal', 'en-official',
    ])
  })

  it('builds hot shelves preferring current language and backfilling to limit', () => {
    const list = [
      item('en-hot', '2026-12-10T00:00:00Z', 900, { languages: ['en'] }),
      item('zh-1', '2026-12-05T00:00:00Z', 120, { languages: ['zh-CN'] }),
      item('zh-2', '2026-12-01T00:00:00Z', 80, { languages: ['zh-CN'] }),
      item('en-2', '2026-11-01T00:00:00Z', 50, { languages: ['en'] }),
    ]
    expect(pickHotShelfItems(list, 'downloads', 'zh-CN', 3).map(i => i.id)).toEqual([
      'zh-1', 'zh-2', 'en-hot',
    ])
  })
})
