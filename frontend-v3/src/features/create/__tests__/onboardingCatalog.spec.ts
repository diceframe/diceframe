import { describe, expect, it } from 'vitest'
import type { RuleSummary, WorldSummary } from '@/api/types'
import { classifyRuleExperience, resolveQuickStarters } from '../onboardingCatalog'

describe('onboardingCatalog', () => {
  it('classifies tactical, classic d20, d100 investigation, and freeform story rules from real server capabilities', () => {
    const tactical = classifyRuleExperience({
      rule_id: 'dnd2024_srd',
      dice_system: 'd20',
      ruleset_runtime: {
        capabilities: {
          character_builder: 'professional',
          deterministic_combat: true,
          authoritative_intents: true,
          character_workbench: true,
        },
      },
    })
    expect(tactical.tier).toBe('tactical')
    expect(tactical.playstyle).toBe('combat')
    expect(tactical.diceHintKey).toBe('ruleDiceHintD20')
    expect(tactical.cautionKey).toBeUndefined()

    const legacyClassic = classifyRuleExperience({
      rule_id: 'freeform_fantasy',
      dice_system: 'd20',
      ruleset_runtime: {
        capabilities: {
          character_builder: 'legacy',
          deterministic_combat: false,
          authoritative_intents: false,
          character_workbench: false,
        },
      },
    })
    expect(legacyClassic.tier).toBe('classic')
    expect(legacyClassic.diceHintKey).toBe('ruleDiceHintD20')

    const d100 = classifyRuleExperience({
      rule_id: 'freeform_coc',
      dice_system: 'd100',
      ruleset_runtime: { capabilities: { character_builder: 'legacy', deterministic_combat: false } },
      tags: ['investigation', 'horror'],
    })
    expect(d100.tier).toBe('classic')
    expect(d100.playstyle).toBe('investigation')
    expect(d100.diceHintKey).toBe('ruleDiceHintD100')
    expect(d100.cautionKey).toBe('ruleCautionInvestigation')

    const freeform = classifyRuleExperience({
      rule_id: 'tavern_free',
      dice_system: 'none',
      ruleset_runtime: { capabilities: { character_builder: 'legacy', deterministic_combat: false } },
    })
    expect(freeform.tier).toBe('story')
    expect(freeform.playstyle).toBe('story')
    expect(freeform.diceHintKey).toBe('ruleDiceHintNone')
  })

  it('resolves available starters dynamically and skips missing templates gracefully', () => {
    const worlds: WorldSummary[] = [
      { world_id: 'default_fantasy', name: '奇幻世界' },
      { world_id: 'default_fantasy_en', name: 'Fantasy World' },
      { world_id: 'coc_horror', name: '克苏鲁雾港' },
    ]
    const rules: RuleSummary[] = [
      { rule_id: 'freeform_fantasy', dice_system: 'none' },
      { rule_id: 'freeform_coc', dice_system: 'none' },
      { rule_id: 'base_d20', dice_system: 'd20' },
    ]
    const zhStarters = resolveQuickStarters(worlds, rules, 'zh-CN')
    expect(zhStarters.map(s => s.id)).toEqual(['starter-fantasy', 'starter-mystery', 'starter-d20-combat'])
    expect(zhStarters[0]?.worldId).toBe('default_fantasy')

    const enStarters = resolveQuickStarters(worlds, rules, 'en')
    expect(enStarters[0]?.worldId).toBe('default_fantasy_en')
  })

  it('prefers explicit server-declared rule.experience metadata and supports custom localized text', () => {
    const customDeclared = classifyRuleExperience({
      rule_id: 'homebrew_mystery',
      dice_system: 'd20',
      experience: {
        tier: 'story',
        playstyle: 'investigation',
        dice_hint: { 'zh-CN': '使用塔罗牌决定命运', en: 'Draw tarot cards to resolve fate' },
        caution: { 'zh-CN': '本规则无战斗数值', en: 'No combat stats in this rule' },
      },
    }, 'zh-CN')
    expect(customDeclared.tier).toBe('story')
    expect(customDeclared.playstyle).toBe('investigation')
    expect(customDeclared.diceHintText).toBe('使用塔罗牌决定命运')
    expect(customDeclared.cautionText).toBe('本规则无战斗数值')

    const enDeclared = classifyRuleExperience({
      rule_id: 'homebrew_mystery',
      dice_system: 'd20',
      experience: {
        tier: 'classic',
        playstyle: 'combat',
        dice_hint: { 'zh-CN': '使用塔罗牌决定命运', en: 'Draw tarot cards to resolve fate' },
      },
    }, 'en')
    expect(enDeclared.diceHintText).toBe('Draw tarot cards to resolve fate')
    expect(enDeclared.cautionKey).toBeUndefined()
  })
})
