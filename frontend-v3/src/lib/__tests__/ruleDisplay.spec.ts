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

  it('resolves attribute labels per locale without leaking Chinese rule names into non-zh locales', () => {
    const zhT = (k: string) => (k === 'attrStrength' ? '力量' : k)
    const deT = (k: string) => (k === 'attrStrength' ? 'Stärke' : k)
    const serverAttrs = [
      { key: 'str', name: '力量', name_en: 'STR' },
      { key: 'wuxia_qi', name: '内力', name_en: 'Inner Qi' },
    ]
    // Chinese locale keeps custom server rule names
    expect(localizeAttrKey('str', zhT, [{ key: 'str', name: '体魄', name_en: 'BOD' }], 'zh-CN')).toBe('体魄')
    expect(localizeAttrKey('str', zhT, undefined, 'zh-CN')).toBe('力量')
    // Non-Chinese locale uses i18n first, then name_en for custom attributes (never Chinese)
    expect(localizeAttrKey('str', deT, serverAttrs, 'de')).toBe('Stärke')
    expect(localizeAttrKey('wuxia_qi', deT, serverAttrs, 'de')).toBe('Inner Qi')
    expect(localizeAttrKey('custom_stat', deT, undefined, 'de')).toBe('custom_stat')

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
  it('maps sanity and luck keys to locale keys in both label helpers', () => {
    const zhT = (k: string) => ({ attrSan: '理智', attrLuck: '幸运' }[k] || k)
    expect(localizeAttrKey('sanity', zhT)).toBe('理智')
    expect(localizeAttrKey('san', zhT)).toBe('理智')
    expect(localizeAttrKey('luck', zhT)).toBe('幸运')
    expect(englishAttrKey('sanity')).toBe('SAN')
  })
})
