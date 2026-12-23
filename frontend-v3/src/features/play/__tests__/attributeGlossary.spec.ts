import { describe, expect, it } from 'vitest'
import { resolveAttributeHelp } from '../attributeGlossary'

describe('attributeGlossary', () => {
  const fakeT = (key: string) => `t:${key}`

  it('prioritizes rule-supplied description over generic glossary fallback', () => {
    const ruleAttrs = [{ key: 'str', description: 'Custom melee power stat' }]
    expect(resolveAttributeHelp('STR', fakeT, ruleAttrs)).toBe('Custom melee power stat')
  })

  it('does not apply another rule glossary when the rule attribute has no description', () => {
    const ruleAttrs = [{ key: 'str', name: 'Mana', description: '' }]
    expect(resolveAttributeHelp('str', fakeT, ruleAttrs)).toBe('')
    expect(resolveAttributeHelp('unknown_custom_stat', fakeT, [{ key: 'unknown_custom_stat' }])).toBe('')
  })

  it('strips a duplicated leading label from a rule description', () => {
    const ruleAttrs = [{ key: 'str', name: '力量', name_en: 'STR', description: '力量：影响近战。' }]
    expect(resolveAttributeHelp('str', fakeT, ruleAttrs)).toBe('影响近战。')
  })

  it('falls back to canonical i18n glossary keys for derived stats and legacy data', () => {
    expect(resolveAttributeHelp('str', fakeT)).toBe('t:attrHelpStr')
    expect(resolveAttributeHelp('Sanity', fakeT)).toBe('t:attrHelpSan')
    expect(resolveAttributeHelp('armor_class', fakeT)).toBe('t:attrHelpAc')
    expect(resolveAttributeHelp('unknown_custom_stat', fakeT)).toBe('')
  })
})
