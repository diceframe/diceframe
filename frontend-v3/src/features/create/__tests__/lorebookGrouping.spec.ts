import { describe, expect, it } from 'vitest'
import type { LorebookCard, WorldSummary } from '@/api/types'
import { groupLorebooksForCreate } from '../lorebookGrouping'

const WORLDS: WorldSummary[] = [
  { id: 'wuxia', name: '烟雨江湖' },
  { id: 'isekai', name: '日式异世界' },
]

function makeBook(overrides: Partial<LorebookCard> & Record<string, unknown>): LorebookCard {
  return {
    id: 'b1',
    name: '主世界书',
    ...overrides,
  } as LorebookCard
}

describe('lorebookGrouping', () => {
  it('groups books by current world first, then other worlds, global, and unbound', () => {
    const books = [
      makeBook({ id: 'b-unbound', name: '通用设定集', bindings: [], entry_count: 5 }),
      makeBook({ id: 'b-global', name: '全局规则书', bindings: [{ scope_kind: 'global', scope_id: '' }], entry_count: 12 }),
      makeBook({ id: 'b-isekai', name: '主世界书', bindings: [{ scope_kind: 'world', scope_id: 'isekai', role: 'primary' }], primary: true, entry_count: 9 }),
      makeBook({ id: 'b-wuxia', name: '主世界书', bindings: [{ scope_kind: 'world', scope_id: 'wuxia', role: 'primary' }], primary: true, entry_count: 14 }),
    ]

    const groups = groupLorebooksForCreate(books, WORLDS, 'wuxia')
    expect(groups.map(g => g.kind)).toEqual(['current_world', 'world', 'global', 'unbound'])
    expect(groups[0].worldName).toBe('烟雨江湖')
    expect(groups[0].books[0].isPrimary).toBe(true)
    expect(groups[0].books[0].entryCount).toBe(14)
    expect(groups[1].worldName).toBe('日式异世界')
  })

  it('filters by world name as well as book name and description', () => {
    const books = [
      makeBook({ id: 'b-isekai', name: '主世界书', bindings: [{ scope_kind: 'world', scope_id: 'isekai' }] }),
      makeBook({ id: 'b-wuxia', name: '主世界书', bindings: [{ scope_kind: 'world', scope_id: 'wuxia' }] }),
    ]

    const matched = groupLorebooksForCreate(books, WORLDS, '', '异世界')
    expect(matched).toHaveLength(1)
    expect(matched[0].books).toHaveLength(1)
    expect(matched[0].books[0].book.id).toBe('b-isekai')
  })
})
