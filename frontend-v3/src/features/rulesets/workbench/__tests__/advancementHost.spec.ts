import { describe, expect, it } from 'vitest'
import {
  canonicalCharacterOf,
  characterLevelOf,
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
