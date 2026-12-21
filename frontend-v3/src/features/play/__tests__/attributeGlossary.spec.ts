import { describe, expect, it } from 'vitest'
import { resolveAttributeHelp } from '../attributeGlossary'

describe('attributeGlossary', () => {
  const fakeT = (key: string) => `t:${key}`

  it('prioritizes rule-supplied description over generic glossary fallback', () => {
    const ruleAttrs = [{ key: 'str', description: 'Custom melee power stat' }]
    expect(resolveAttributeHelp('STR', fakeT, ruleAttrs)).toBe('Custom melee power stat')
  })

  it('falls back to canonical i18n glossary keys for standard attributes and derived stats', () => {
    expect(resolveAttributeHelp('str', fakeT)).toBe('t:attrHelpStr')
    expect(resolveAttributeHelp('Sanity', fakeT)).toBe('t:attrHelpSan')
    expect(resolveAttributeHelp('armor_class', fakeT)).toBe('t:attrHelpAc')
    expect(resolveAttributeHelp('unknown_custom_stat', fakeT)).toBe('')
  })
})
