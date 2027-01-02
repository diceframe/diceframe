import { describe, expect, it } from 'vitest'
import type { ModuleMarketItem } from '../api'
import { dedupeMarketItems, localCompatStatus, marketItemKey } from '../marketCompat'

function item(overrides: Partial<ModuleMarketItem>): ModuleMarketItem {
  return {
    id: 'harbor',
    name: 'Harbor',
    version: '1.0.0',
    description: '',
    ...overrides,
  }
}

describe('marketCompat (F01)', () => {
  it('deduplicates strictly by (source_id, id) and keeps same-ID entries from different stores separate', () => {
    const list = [
      item({ id: 'harbor', source_id: 'official' }),
      item({ id: 'harbor', source_id: 'official' }),
      item({ id: 'harbor', source_id: 'store-a' }),
      item({ id: 'harbor', source_id: 'store-b' }),
    ]
    const deduped = dedupeMarketItems(list)
    expect(deduped).toHaveLength(3)
    expect(deduped.map(marketItemKey)).toEqual([
      'official:harbor',
      'store-a:harbor',
      'store-b:harbor',
    ])
  })

  it('never infers compatibility from display tags or ruleset_targets', () => {
    expect(localCompatStatus(item({ ruleset_targets: ['core:alpha'], tags: ['alpha'] }))).toBe('unknown')
    expect(localCompatStatus(item({ system_agnostic: true }))).toBe('system_agnostic')
    expect(localCompatStatus(item({
      ruleset_targets: ['community:tide'],
      local_compatibility: { status: 'incompatible', missing_runtimes: ['community:tide'] },
    }))).toBe('incompatible')
    expect(localCompatStatus(item({
      local_compatibility: { status: 'compatible' },
    }))).toBe('compatible')
  })
})
