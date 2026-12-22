import { describe, expect, it } from 'vitest'
import {
  MAX_CHARACTER_LEVEL,
  canonicalCharacterOf,
  characterLevelOf,
  clampGoalLevel,
  pendingAdvancementComplete,
  pendingAdvancementGroups,
  pendingAdvancementRepairEntry,
  pendingInfoRows,
  pendingSelectedAbility,
  pendingSelectedFeat,
  pendingSpellChoices,
  pendingSpellComplete,
  pendingSpellDeficit,
  pendingSpellRows,
  pendingSubclassOptions,
  resolveAdvancementContentLocale,
  resolveAdvancementRuleId,
  resolveAdvancementSession,
  resolveAdvancementTarget,
} from '../advancementHost'

function canonical(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    locale: 'zh-CN',
    build: { level: 4 },
    rule_binding: { rule_id: 'dnd2024_srd', runtime_id: 'core:dnd2024', runtime_version: 1 },
    ...over,
  }
}

function character(over: Record<string, unknown> = {}): Record<string, unknown> {
  return { ruleset_character: canonical(), ...over }
}

describe('advancement host resolution', () => {
  it('prefers a card target and requires both seat fields', () => {
    expect(resolveAdvancementTarget({ cardId: 'card-1', gameKey: 'g1', userId: 'u1' }))
      .toEqual({ kind: 'card', card_id: 'card-1' })
    expect(resolveAdvancementTarget({ cardId: '  ', gameKey: ' g1 ', userId: ' u1 ' }))
      .toEqual({ kind: 'seat', game_key: 'g1', user_id: 'u1' })
    expect(resolveAdvancementTarget({ gameKey: 'g1' })).toBeNull()
    expect(resolveAdvancementTarget({ userId: 'u1' })).toBeNull()
    expect(resolveAdvancementTarget({})).toBeNull()
  })

  it('resolves ruleId from prop, binding, then top-level character field', () => {
    expect(resolveAdvancementRuleId({ character: character(), ruleId: ' explicit_rule ' })).toBe('explicit_rule')
    expect(resolveAdvancementRuleId({ character: character() })).toBe('dnd2024_srd')
    const bindingless = { ruleset_character: { build: { level: 2 } }, rule_id: 'fallback_rule' }
    expect(resolveAdvancementRuleId({ character: bindingless })).toBe('fallback_rule')
    expect(resolveAdvancementRuleId({ character: { ruleset_character: { build: { level: 2 } } } })).toBe('')
  })

  it('only accepts a nested plain object as canonical character', () => {
    expect(canonicalCharacterOf(character())).toEqual(canonical())
    expect(canonicalCharacterOf({ ruleset_character: [] })).toBeNull()
    expect(canonicalCharacterOf({ ruleset_character: 'x' })).toBeNull()
    expect(canonicalCharacterOf({})).toBeNull()
  })

  it('reads the authoritative build level before fallbacks and rejects bad values', () => {
    expect(characterLevelOf(character())).toBe(4)
    expect(characterLevelOf({
      ruleset_character: { build: { level: 3 }, level: 9, progression: { level: 8 } },
      level: 7,
    })).toBe(3)
    expect(characterLevelOf({
      ruleset_character: { progression: { level: 6 }, level: 5 },
      level: 7,
    })).toBe(5)
    expect(characterLevelOf({ ruleset_character: { build: { level: 2.9 } } })).toBe(2)
    expect(characterLevelOf({ ruleset_character: { build: { level: 0 } } })).toBeNull()
    expect(characterLevelOf({ ruleset_character: { build: { level: 'nope' } } })).toBeNull()
    expect(characterLevelOf({ ruleset_character: {} })).toBeNull()
    expect(characterLevelOf({ level: 4 })).toBeNull()
  })

  it('maps canonical locale, then language prop, to the content locale', () => {
    expect(resolveAdvancementContentLocale('en', character())).toBe('zh-CN')
    const english = character({ ruleset_character: canonical({ locale: '' }) })
    expect(resolveAdvancementContentLocale('en-US', english)).toBe('en')
    expect(resolveAdvancementContentLocale('zh-TW', english)).toBe('zh-CN')
    expect(resolveAdvancementContentLocale(undefined, { ruleset_character: canonical({ locale: '' }), language: 'zh' }))
      .toBe('zh-CN')
    expect(resolveAdvancementContentLocale(undefined, { ruleset_character: canonical({ locale: '' }) })).toBe('en')
  })

  it('builds a ready session with a stable key and level + 1', () => {
    const result = resolveAdvancementSession({
      character: character(),
      gameKey: 'g1',
      userId: 'u1',
      ruleId: 'dnd2024_srd',
    })
    expect(result.kind).toBe('ready')
    if (result.kind !== 'ready') throw new Error('expected ready session')
    expect(result.session.target).toEqual({ kind: 'seat', game_key: 'g1', user_id: 'u1' })
    expect(result.session.targetLevel).toBe(5)
    expect(result.session.ruleId).toBe('dnd2024_srd')
    expect(result.session.contentLocale).toBe('zh-CN')
    expect(result.session.key).toBe('dnd2024_srd|seat:g1:u1|5|zh-CN')

    const again = resolveAdvancementSession({
      character: character(),
      cardId: 'card-1',
    })
    expect(again.kind).toBe('ready')
    if (again.kind !== 'ready') throw new Error('expected ready session')
    expect(again.session.key).toBe('dnd2024_srd|card:card-1|5|zh-CN')
  })

  it('reports no-target and unavailable sessions without throwing', () => {
    expect(resolveAdvancementSession({ character: character() })).toEqual({ kind: 'no-target' })
    expect(resolveAdvancementSession({ character: { level: 4 }, cardId: 'card-1' }))
      .toEqual({ kind: 'unavailable' })
    expect(resolveAdvancementSession({
      character: { ruleset_character: { build: { level: 4 } } },
      cardId: 'card-1',
    })).toEqual({ kind: 'unavailable' })
    expect(resolveAdvancementSession({
      character: { ruleset_character: { build: { level: 4 }, rule_binding: { rule_id: 'r1' } } },
      cardId: 'card-1',
      ruleId: 'override_rule',
    }).kind).toBe('ready')
    expect(resolveAdvancementSession({
      character: { ruleset_character: { build: {}, rule_binding: { rule_id: 'r1' } } },
      cardId: 'card-1',
    })).toEqual({ kind: 'unavailable' })
  })

  it('extracts pending subclass options only from a subclass repair row', () => {
    expect(pendingSubclassOptions({
      id: 'subclass_ref',
      options: [
        { value: 'subclass:champion', name: 'Champion' },
        { value: 'subclass:battle_master', label: 'Battle Master' },
        { value: '' },
      ],
    })).toEqual([
      { value: 'subclass:champion', label: 'Champion' },
      { value: 'subclass:battle_master', label: 'Battle Master' },
    ])
    expect(pendingSubclassOptions({ id: 'advancements', options: [{ value: 'x', name: 'X' }] })).toBeNull()
    expect(pendingSubclassOptions({ id: 'subclass_ref', options: [] })).toBeNull()
    expect(pendingSubclassOptions(null)).toBeNull()
  })
})

describe('advancement chain helpers', () => {
  it('reports max-level instead of a ready session at level 20', () => {
    expect(MAX_CHARACTER_LEVEL).toBe(20)
    expect(resolveAdvancementSession({
      character: character({ ruleset_character: canonical({ build: { level: 20 } }) }),
      cardId: 'card-1',
      ruleId: 'r1',
    })).toEqual({ kind: 'max-level' })
    expect(resolveAdvancementSession({
      character: character({ ruleset_character: canonical({ build: { level: 19 } }) }),
      cardId: 'card-1',
      ruleId: 'r1',
    }).kind).toBe('ready')
  })

  it('clamps the chain goal level into current+1..20', () => {
    expect(clampGoalLevel(4)).toBe(5)
    expect(clampGoalLevel(4, 1)).toBe(5)
    expect(clampGoalLevel(4, 8)).toBe(8)
    expect(clampGoalLevel(4, 28)).toBe(20)
    expect(clampGoalLevel(19, 25)).toBe(20)
    expect(clampGoalLevel(20, 21)).toBeNull()
    expect(clampGoalLevel(Number.NaN, 5)).toBeNull()
    expect(clampGoalLevel(4, Number.NaN)).toBe(5)
  })
})

function pendingRows(): Record<string, unknown>[] {
  return [
    {
      id: 'feat_ref',
      kind: 'single',
      level: 4,
      options: [
        {
          value: 'feat:asi',
          name: 'Ability Score Improvement',
          description: 'Gain +2.',
          available: true,
          ability_increase: { points: 2, allowed: 'any', maximum: 20, pattern: '2_or_1_1', auto: null },
        },
        {
          value: 'feat:resilient',
          name: 'Resilient',
          available: true,
          ability_increase: { points: 1, allowed: ['con'], maximum: 20, pattern: '1', auto: { ability: 'con', points: 1 } },
        },
        {
          value: 'feat:grappler',
          name: 'Grappler',
          available: true,
          ability_increase: null,
        },
        {
          value: 'feat:locked',
          name: 'Locked',
          available: false,
          ability_increase: { points: 1, allowed: ['str'], maximum: 20, pattern: '1', auto: null },
        },
      ],
    },
    {
      id: 'ability_score_increases',
      kind: 'ability_increase',
      level: 4,
      total: 2,
      maximum_score: 20,
      allowed: 'any',
      pattern: '2_or_1_1',
      auto: null,
    },
    {
      id: 'cantrip_count',
      kind: 'spell_selection',
      level: 5,
      expected: 3,
      actual: 2,
      reason: 'level 5 needs three cantrips',
    },
  ]
}

describe('pending advancement repair helpers', () => {
  it('groups feat/boon and ability rows by level and keeps spell rows as info only', () => {
    const rows = pendingRows() as Record<string, unknown>[]
    const groups = pendingAdvancementGroups(rows)
    expect(groups).toHaveLength(1)
    const group = groups[0]!
    expect(group.level).toBe(4)
    expect(group.featId).toBe('feat_ref')
    expect(group.featOptions.map((option) => option.value)).toEqual([
      'feat:asi',
      'feat:resilient',
      'feat:grappler',
      'feat:locked',
    ])
    expect(group.featOptions[3]!.available).toBe(false)
    expect(group.ability).toEqual({
      points: 2,
      allowed: 'any',
      maximum: 20,
      pattern: '2_or_1_1',
      auto: null,
    })
    expect(pendingInfoRows(rows)).toEqual([
      { id: 'cantrip_count', level: 5, reason: 'level 5 needs three cantrips' },
    ])
  })

  it('uses the selected feat profile, falling back to the group profile when absent', () => {
    const group = pendingAdvancementGroups(pendingRows())[0]!
    const asi = pendingSelectedFeat(group, 'feat:asi')
    expect(pendingSelectedAbility(group, asi)?.points).toBe(2)
    const resilient = pendingSelectedFeat(group, 'feat:resilient')
    expect(pendingSelectedAbility(group, resilient)?.auto).toEqual({ ability: 'con', points: 1 })
    const grappler = pendingSelectedFeat(group, 'feat:grappler')
    expect(pendingSelectedAbility(group, grappler)).toBeNull()
    const inherited = pendingSelectedAbility(group, {
      value: 'feat:plain',
      label: 'Plain',
      description: '',
      available: true,
      abilityIncrease: undefined,
    })
    expect(inherited?.points).toBe(2)
  })

  it('requires an available feat and a complete ability split before submitting', () => {
    const group = pendingAdvancementGroups(pendingRows())[0]!
    expect(pendingAdvancementComplete(group, undefined)).toBe(false)
    expect(pendingAdvancementComplete(group, { featRef: 'feat:locked', increments: {} })).toBe(false)
    expect(pendingAdvancementComplete(group, { featRef: 'feat:grappler', increments: {} })).toBe(true)
    expect(pendingAdvancementComplete(group, { featRef: 'feat:resilient', increments: { con: 1 } })).toBe(true)
    expect(pendingAdvancementComplete(group, { featRef: 'feat:resilient', increments: {} })).toBe(true)
    expect(pendingAdvancementComplete(group, { featRef: 'feat:asi', increments: { str: 2 } })).toBe(true)
    expect(pendingAdvancementComplete(group, { featRef: 'feat:asi', increments: { str: 1 } })).toBe(false)
    expect(pendingAdvancementComplete(group, { featRef: 'feat:asi', increments: { str: 1, dex: 1 } })).toBe(true)
  })

  it('builds a repair entry per selected feat shape', () => {
    const group = pendingAdvancementGroups(pendingRows())[0]!
    expect(pendingAdvancementRepairEntry(group, undefined)).toBeNull()
    expect(pendingAdvancementRepairEntry(group, { featRef: '', increments: {} })).toBeNull()
    expect(pendingAdvancementRepairEntry(group, { featRef: 'feat:asi', increments: { str: 2 } }))
      .toEqual({ level: 4, feat_ref: 'feat:asi', ability_score_increases: { str: 2 } })
    expect(pendingAdvancementRepairEntry(group, { featRef: 'feat:resilient', increments: {} }))
      .toEqual({ level: 4, feat_ref: 'feat:resilient', ability_score_increases: { con: 1 } })
    expect(pendingAdvancementRepairEntry(group, { featRef: 'feat:grappler', increments: { str: 1 } }))
      .toEqual({ level: 4, feat_ref: 'feat:grappler' })
  })

  it('keeps epic boon slots labelled with epic_boon_ref', () => {
    const rows = [
      { id: 'ability_score_increases', kind: 'ability_increase', level: 19, total: 1, maximum_score: 30, allowed: ['str'], pattern: '1', auto: { ability: 'str', points: 1 } },
      { id: 'epic_boon_ref', kind: 'single', level: 19, options: [{ value: 'feat:boon_of_fate', name: 'Boon of Fate', available: true, ability_increase: null }] },
    ]
    const group = pendingAdvancementGroups(rows)[0]!
    expect(group.featId).toBe('epic_boon_ref')
    expect(pendingAdvancementRepairEntry(group, { featRef: 'feat:boon_of_fate', increments: {} }))
      .toEqual({ level: 19, epic_boon_ref: 'feat:boon_of_fate' })
  })
})

describe('pending spell repair helpers', () => {
  const spellRow = (over: Record<string, unknown> = {}) => ({
    id: 'prepared_spell_count',
    kind: 'spell_selection',
    level: 5,
    expected: 2,
    actual: 1,
    list_key: 'prepared_spell_refs',
    selected_refs: ['spell:light'],
    options: [
      { value: 'spell:light', name: 'Light', level: 0 },
      { value: 'spell:mage_armor', name: 'Mage Armor', level: 1 },
    ],
    reason: 'level 5 expects two prepared spells',
    ...over,
  })

  it('parses only spell rows that carry a list and options', () => {
    const rows = [
      spellRow(),
      { id: 'cantrip_count', kind: 'spell_selection', level: 5, expected: 3, actual: 2, reason: 'legacy notice' },
      spellRow({ id: 'cantrip_count', list_key: 'cantrip_refs', options: [] }),
      spellRow({ id: 'cantrip_count', list_key: 'unknown_list' }),
      { id: 'feat_ref', kind: 'single', level: 4, options: [] },
    ]
    const parsed = pendingSpellRows(rows)
    expect(parsed).toHaveLength(1)
    expect(parsed[0]).toMatchObject({
      id: 'prepared_spell_count',
      listKey: 'prepared_spell_refs',
      expected: 2,
      selected: ['spell:light'],
    })
    expect(parsed[0]!.options[1]).toEqual({ value: 'spell:mage_armor', name: 'Mage Armor', level: 1 })
    expect(pendingInfoRows(rows).map((row) => row.reason)).toEqual([
      'legacy notice',
      'level 5 expects two prepared spells',
      'level 5 expects two prepared spells',
    ])
  })

  it('requires exactly the missing count and builds the complete list', () => {
    const row = pendingSpellRows([spellRow({ expected: 3 })])[0]!
    expect(pendingSpellDeficit(row)).toBe(2)
    expect(pendingSpellComplete(row, [])).toBe(false)
    expect(pendingSpellComplete(row, ['spell:mage_armor'])).toBe(false)
    expect(pendingSpellComplete(row, ['spell:mage_armor', 'spell:sleep'])).toBe(true)
    expect(pendingSpellComplete(row, ['spell:mage_armor', 'spell:sleep', 'spell:shield'])).toBe(false)
    expect(pendingSpellComplete(row, ['spell:light'])).toBe(false)
    expect(pendingSpellChoices(row, ['spell:mage_armor', 'spell:mage_armor', 'spell:light']))
      .toEqual(['spell:light', 'spell:mage_armor'])
  })

  it('reports no spell rows for an empty or non-spell payload', () => {
    expect(pendingSpellRows(null)).toEqual([])
    expect(pendingSpellRows([{ id: 'subclass_ref', kind: 'single', level: 3, options: [] }])).toEqual([])
  })
})
