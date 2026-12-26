import { describe, expect, it } from 'vitest'
import { countRuleSources, isCommunityRule, matchesRuleSource } from '../ruleFilter'

describe('ruleFilter', () => {
  const builtin = { custom: false }
  const userCustom = { custom: true }
  const packRule = { custom: false, plugin_id: 'my-content-pack' }

  it('classifies built-in rules separately from user-created and plugin/pack rules', () => {
    expect(isCommunityRule(builtin)).toBe(false)
    expect(isCommunityRule(userCustom)).toBe(true)
    expect(isCommunityRule(packRule)).toBe(true)
  })

  it('filters and counts built-in vs community rules accurately', () => {
    const all = [builtin, userCustom, packRule]
    expect(all.filter(r => matchesRuleSource(r, 'all'))).toHaveLength(3)
    expect(all.filter(r => matchesRuleSource(r, 'builtin'))).toEqual([builtin])
    expect(all.filter(r => matchesRuleSource(r, 'community'))).toEqual([userCustom, packRule])
    expect(countRuleSources(all)).toEqual({ all: 3, builtin: 1, community: 2 })
  })
})
