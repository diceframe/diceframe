import { describe, expect, it } from 'vitest'
import type { CharacterCard } from '@/api/types'
import {
  cardId,
  cardTopStats,
  filterAndSortCards,
  isCardShared,
  isPluginCard,
  selectBatchShareTargets,
} from '../characterCardList'

function card(partial: Partial<CharacterCard> & Record<string, unknown>): CharacterCard {
  return { character_name: 'Aria', ...partial } as CharacterCard
}

describe('characterCardList helpers', () => {
  it('resolves card identity and share/plugin flags', () => {
    expect(cardId(card({ card_id: 'c1', id: 'i1' }))).toBe('c1')
    expect(cardId(card({ id: 'i1' }))).toBe('i1')
    expect(cardId(card({}))).toBe('')

    expect(isPluginCard(card({ source_plugin: 'pack' }))).toBe(true)
    expect(isPluginCard(card({}))).toBe(false)

    expect(isCardShared(card({ source_plugin: 'pack' }))).toBe(true)
    expect(isCardShared(card({ owner_scope: 'shared' }))).toBe(true)
    expect(isCardShared(card({ owner_scope: 'private' }))).toBe(false)
  })

  it('returns top three numeric attributes sorted descending', () => {
    const stats = cardTopStats(card({
      character_sheet: { attributes: { str: 12, dex: 15, con: 8, int: 'n/a', wis: 10 } },
    }), key => key)

    expect(stats.map(item => item.value)).toEqual([15, 12, 10])
    expect(stats.every(item => typeof item.label === 'string' && item.label.length > 0)).toBe(true)
  })

  it('falls back to top-level attributes when character_sheet attributes are absent', () => {
    const stats = cardTopStats(card({ attributes: { str: 9, dex: 14 } }), key => key)
    expect(stats.map(item => item.value)).toEqual([14, 9])
  })

  it('filters by rule and search text across identity fields', () => {
    const cards = [
      card({ card_id: '1', character_name: 'Aria', rule_id: 'dnd5e', race: 'Elf' }),
      card({ card_id: '2', character_name: 'Borin', rule_id: 'coc', class: 'Detective' }),
      card({ card_id: '3', character_name: 'Cyra', rule_id: 'dnd5e', background: 'Soldier' }),
    ]

    expect(filterAndSortCards(cards, { search: '', ruleFilter: 'dnd5e', sortBy: 'recent' }).map(cardId)).toEqual(['1', '3'])
    expect(filterAndSortCards(cards, { search: '  elf ', ruleFilter: '', sortBy: 'recent' }).map(cardId)).toEqual(['1'])
    expect(filterAndSortCards(cards, { search: 'detective', ruleFilter: '', sortBy: 'recent' }).map(cardId)).toEqual(['2'])
    expect(filterAndSortCards(cards, { search: 'soldier', ruleFilter: '', sortBy: 'recent' }).map(cardId)).toEqual(['3'])
  })

  it('sorts by name and by level descending', () => {
    const cards = [
      card({ card_id: '1', character_name: 'Cyra', level: 2 }),
      card({ card_id: '2', character_name: 'Aria', card_preview: { level: 7 } }),
      card({ card_id: '3', character_name: 'Borin', level: 4 }),
    ]

    expect(filterAndSortCards(cards, { search: '', ruleFilter: '', sortBy: 'name' }).map(cardId)).toEqual(['2', '3', '1'])
    expect(filterAndSortCards(cards, { search: '', ruleFilter: '', sortBy: 'level' }).map(cardId)).toEqual(['2', '3', '1'])
    expect(filterAndSortCards(cards, { search: '', ruleFilter: '', sortBy: 'recent' }).map(cardId)).toEqual(['1', '2', '3'])
  })

  it('orders recent cards by updated time, with legacy card id timestamps as fallback', () => {
    const cards = [
      card({ card_id: 'old', character_name: 'Old', updated_at: 1_700_000_000_000 }),
      card({ card_id: 'card_1700000001000000000_deadbeef', character_name: 'Legacy' }),
      card({ card_id: 'new', character_name: 'New', updated_at: 1_700_000_005_000 }),
    ]

    expect(filterAndSortCards(cards, { search: '', ruleFilter: '', sortBy: 'recent' }).map(cardId)).toEqual([
      'new',
      'card_1700000001000000000_deadbeef',
      'old',
    ])
  })

  it('partitions batch share targets, skipping plugin/passport cards and unknown ids', () => {
    const cards = [
      card({ card_id: 'normal' }),
      card({ card_id: 'shared', owner_scope: 'shared' }),
      card({ card_id: 'plugin', source_plugin: 'pack' }),
      card({ card_id: 'passport', owner_scope: 'passport:user-1' }),
    ]

    const result = selectBatchShareTargets(cards, ['normal', 'shared', 'plugin', 'passport', 'missing'])
    expect(result.targets).toEqual(['normal', 'shared'])
    expect(result.skipped).toBe(2)
  })
})
