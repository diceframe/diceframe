import { describe, expect, it } from 'vitest'
import {
  computePointBuySpent,
  parseBuilderChoicesResponse,
  STANDARD_ARRAY_VALUES,
  stepForIssueField,
  swapAbilityValue,
} from '../builderTypes'

describe('dnd2024 builder helpers', () => {
  it('computes 27-point buy spend accurately', () => {
    expect(computePointBuySpent({ str: 8, dex: 8, con: 8, int: 8, wis: 8, cha: 8 })).toBe(0)
    expect(computePointBuySpent({ str: 15, dex: 15, con: 15, int: 8, wis: 8, cha: 8 })).toBe(27)
    expect(computePointBuySpent({ str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 })).toBe(27)
  })

  it('swaps standard array scores without creating duplicates', () => {
    const start = { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 }
    const next = swapAbilityValue(start, 'int', 15, STANDARD_ARRAY_VALUES)
    expect(next.int).toBe(15)
    expect(next.str).toBe(12)
    expect(Object.values(next).sort((a, b) => b - a)).toEqual([...STANDARD_ARRAY_VALUES])
  })

  it('parses builderChoices response envelope safely', () => {
    const parsed = parseBuilderChoicesResponse({
      choices: {
        classes: [{ ref: 'class:wizard', name: 'Wizard' }],
        class_skill_count: 2,
        class_spells: {
          cantrips: [{ ref: 'spell:fire_bolt', name: 'Fire Bolt', level: 0 }],
          leveled_spells: [],
          requirements: { cantrip_count: 3, spellbook_minimum: 6, prepared_spell_count: 4 },
        },
      },
    })
    expect(parsed.classes).toHaveLength(1)
    expect(parsed.class_skill_count).toBe(2)
    expect(parsed.class_spells?.requirements.cantrip_count).toBe(3)
  })

  it('parses origin feats and background default feat ref', () => {
    const parsed = parseBuilderChoicesResponse({
      choices: {
        origin_feats: [{ ref: 'feat:alert', name: 'Alert' }],
        default_background_feat_ref: 'feat:savage_attacker',
      },
    })
    expect(parsed.origin_feats).toEqual([{ ref: 'feat:alert', name: 'Alert' }])
    expect(parsed.default_background_feat_ref).toBe('feat:savage_attacker')
  })

  it('routes issue fields to the right builder step', () => {
    expect(stepForIssueField('class_ref')).toBe(1)
    expect(stepForIssueField('base_abilities')).toBe(2)
    expect(stepForIssueField('background_ability_bonuses')).toBe(2)
    expect(stepForIssueField('class_skill_refs')).toBe(3)
    expect(stepForIssueField(null, 'cantrips')).toBe(3)
    expect(stepForIssueField('persona.backstory')).toBe(4)
  })
})
