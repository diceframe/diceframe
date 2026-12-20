import { describe, expect, it } from 'vitest'
import {
  englishAttrKey,
  localizeAttrKey,
  normalizeLoreType,
  resolveRuleDescription,
  resolveRuleTitle,
  stripNarrativeTags,
} from '../ruleDisplay'

describe('lib/ruleDisplay', () => {
  it('resolves rule title and description by locale', () => {
    const rule = {
      rule_id: 'dnd5e',
      rule_name: '5E 2024 SRD',
      rule_name_en: '5E 2024 SRD (EN)',
      description: '中文简介',
      description_en: 'English summary',
    }
    expect(resolveRuleTitle(rule, 'zh-CN')).toBe('5E 2024 SRD')
    expect(resolveRuleTitle(rule, 'en')).toBe('5E 2024 SRD (EN)')
    expect(resolveRuleDescription(rule, 'zh-CN')).toBe('中文简介')
    expect(resolveRuleDescription(rule, 'en')).toBe('English summary')
  })

  it('prefers server rule attribute labels before i18n fallback', () => {
    const fakeT = (k: string) => (k === 'attrStr' ? '力量' : k)
    expect(localizeAttrKey('str', fakeT, [{ key: 'str', name: '体魄', name_en: 'BOD' }])).toBe('体魄')
    expect(localizeAttrKey('str', fakeT)).toBe('力量')
    expect(localizeAttrKey('custom_stat', fakeT)).toBe('custom_stat')

    expect(englishAttrKey('str', [{ key: 'str', name: '体魄', name_en: 'BOD' }])).toBe('BOD')
    expect(englishAttrKey('str')).toBe('STR')
    expect(englishAttrKey('will')).toBe('WILL')
  })

  it('normalizes lore types and strips system narrative tags', () => {
    expect(normalizeLoreType('character')).toBe('npc')
    expect(normalizeLoreType('artifact')).toBe('item')
    expect(normalizeLoreType('unknown')).toBe('custom')

    const cleaned = stripNarrativeTags('[SCENE: Tavern]\nYou enter the tavern.\n[HP_CHANGE: -2]\nIt is quiet.')
    expect(cleaned).toBe('You enter the tavern.\n\nIt is quiet.')
  })
})
