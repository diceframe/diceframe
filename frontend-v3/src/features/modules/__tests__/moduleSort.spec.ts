import { describe, expect, it } from 'vitest'
import type { ModuleMarketItem } from '../api'
import { sortModuleMarketItems } from '../moduleSort'

function item(id: string, published_at?: string, downloads = 0): ModuleMarketItem {
  return {
    id,
    name: id,
    version: '1.0.0',
    description: '',
    published_at,
    stats: { downloads_total: downloads },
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
})
