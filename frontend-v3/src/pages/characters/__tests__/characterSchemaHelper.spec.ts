import { describe, expect, it } from 'vitest'
import {
  isNsfwCard,
  parseEquipmentList,
  parseInventoryList,
  rollLocalAbilitiesForSchema,
  suggestAttributesFromSchema,
  validateCharacterSchemaBudget,
} from '../characterSchemaHelper'

describe('characterSchemaHelper', () => {
  it('validates attribute total budget, min/max bounds, and skill budgets', () => {
    const ruleAttrs = [
      { key: 'str', min: 1, max: 10 },
      { key: 'dex', min: 1, max: 10 },
    ]
    const ok = validateCharacterSchemaBudget({
      attrs: [{ key: 'str', value: 6 }, { key: 'dex', value: 6 }],
      ruleAttrs,
      attrTotal: 12,
      skills: [{ name: 'Stealth', value: 3 }],
      maxSkills: 3,
      maxSkillValue: 5,
      skillPointsBudget: 5,
    })
    expect(ok.valid).toBe(true)
    expect(ok.attrOverBudget).toBe(false)
    expect(ok.outOfRangeKeys).toEqual([])

    const overBudget = validateCharacterSchemaBudget({
      attrs: [{ key: 'str', value: 11 }, { key: 'dex', value: 6 }],
      ruleAttrs,
      attrTotal: 12,
      skills: [{ name: 'Stealth', value: 6 }, { name: 'Lore', value: 2 }],
      maxSkills: 1,
      maxSkillValue: 5,
      skillPointsBudget: 5,
    })
    expect(overBudget.valid).toBe(false)
    expect(overBudget.attrOverBudget).toBe(true)
    expect(overBudget.outOfRangeKeys).toEqual(['str'])
    expect(overBudget.skillOverCount).toBe(true)
    expect(overBudget.skillOverBudget).toBe(true)
  })

  it('suggests balanced attributes within schema total', () => {
    const attrs = suggestAttributesFromSchema([
      { key: 'str', min: 3, max: 10 },
      { key: 'dex', min: 3, max: 10 },
      { key: 'int', min: 3, max: 10 },
    ], 15)
    expect(attrs).toEqual([
      { key: 'str', value: 5 },
      { key: 'dex', value: 5 },
      { key: 'int', value: 5 },
    ])
  })

  it('rolls attributes within the configured total budget and per-attribute bounds', () => {
    const specs = [
      { key: 'str', min: 3, max: 18 },
      { key: 'dex', min: 3, max: 18 },
      { key: 'con', min: 3, max: 18 },
      { key: 'int', min: 3, max: 18 },
    ]
    for (let i = 0; i < 20; i += 1) {
      const values = rollLocalAbilitiesForSchema(specs, 30)
      expect(values.reduce((sum, value) => sum + value, 0)).toBe(30)
      expect(values.every(value => value >= 3 && value <= 18)).toBe(true)
    }
    const capped = rollLocalAbilitiesForSchema(specs, 999)
    expect(capped).toEqual([18, 18, 18, 18])
  })

  it('normalizes legacy strings and structured equipment/inventory objects', () => {
    const eq = parseEquipmentList([
      'Iron Sword',
      { name: 'Steel Shield', type: 'armor', damage: 2, slot: 'off_hand', quality: 'rare' },
      { name: '   ' },
    ])
    expect(eq).toEqual([
      { name: 'Iron Sword', type: 'weapon', damage: 0, slot: 'main_hand', quality: 'common' },
      { name: 'Steel Shield', type: 'armor', damage: 2, slot: 'off_hand', quality: 'rare' },
    ])

    const inv = parseInventoryList([
      'Torch',
      { name: 'Healing Potion', qty: 3, effect: '+10 HP' },
    ])
    expect(inv).toEqual([
      { name: 'Torch', qty: 1, effect: '' },
      { name: 'Healing Potion', qty: 3, effect: '+10 HP' },
    ])
  })

  it('detects NSFW flags, ratings, and tags', () => {
    expect(isNsfwCard({ character_name: 'A', nsfw: true })).toBe(true)
    expect(isNsfwCard({ character_name: 'B', content_rating: 'NSFW' })).toBe(true)
    expect(isNsfwCard({ character_name: 'C', tags: ['fantasy', '18+'] })).toBe(true)
    expect(isNsfwCard({ character_name: 'D', tags: ['fantasy', 'knight'] })).toBe(false)
  })
})
