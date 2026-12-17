import { describe, expect, it } from 'vitest'

import { spellCopy } from '../src/features/rulesets/dnd2024/combat/spellCopy'

const LOCALES = ['zh-CN', 'en', 'de', 'ja', 'ru']

describe('spellCopy light-precondition reasons', () => {
  it.each(LOCALES)('gives both light reasons copy in %s', locale => {
    const reasons = spellCopy(locale).reasons
    expect(reasons.requires_dim_light.length).toBeGreaterThan(0)
    expect(reasons.light_unknown.length).toBeGreaterThan(0)
  })
})
