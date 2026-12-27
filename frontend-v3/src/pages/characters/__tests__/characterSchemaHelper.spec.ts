import { describe, expect, it } from 'vitest'
import {
  classSkillFill,
  isNsfwCard,
  parseEquipmentList,
  parseInventoryList,
  rerollAttributeValue,
  rollDiceFormula,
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

describe('attribute roll formulas (RT "2d10+25")', () => {
  it('rolls parseable formulas within their dice range', () => {
    for (let i = 0; i < 60; i += 1) {
      const v = rollDiceFormula('2d10+25')
      expect(v).toBeGreaterThanOrEqual(27)
      expect(v).toBeLessThanOrEqual(45)
    }
    for (let i = 0; i < 60; i += 1) {
      const v = rollDiceFormula('3d6-2')
      expect(v).toBeGreaterThanOrEqual(1)
      expect(v).toBeLessThanOrEqual(16)
    }
  })

  it('returns null for unparseable or missing formulas', () => {
    expect(rollDiceFormula('garbage')).toBeNull()
    expect(rollDiceFormula('')).toBeNull()
    expect(rollDiceFormula(undefined)).toBeNull()
    expect(rollDiceFormula(null)).toBeNull()
  })

  it('suggestAttributesFromSchema honors roll formulas instead of splitting the budget', () => {
    const attrs = [
      { key: 'ws', min: 25, max: 45, roll: '2d10+25' },
      { key: 'bs', min: 25, max: 45, roll: '2d10+25' },
    ]
    const out = suggestAttributesFromSchema(attrs, 405)
    expect(out).toHaveLength(2)
    for (const row of out) {
      expect(row.value).toBeGreaterThanOrEqual(27)
      expect(row.value).toBeLessThanOrEqual(45)
    }
  })

  it('suggestAttributesFromSchema keeps budget distribution for formula-less attributes', () => {
    const attrs = [{ key: 'str', min: 3, max: 18 }, { key: 'dex', min: 3, max: 18 }]
    const out = suggestAttributesFromSchema(attrs, 24)
    const total = out.reduce((s, r) => s + r.value, 0)
    expect(total).toBe(24)
  })

  it('rollLocalAbilitiesForSchema honors roll formulas over the budget path', () => {
    const specs = [
      { key: 'ws', min: 25, max: 45, roll: '2d10+25' },
      { key: 'bs', min: 25, max: 45, roll: '2d10+25' },
    ]
    const values = rollLocalAbilitiesForSchema(specs, 405)
    expect(values).toHaveLength(2)
    for (const v of values) {
      expect(v).toBeGreaterThanOrEqual(27)
      expect(v).toBeLessThanOrEqual(45)
    }
  })

  it('rollLocalAbilitiesForSchema still spreads budget when no formulas exist', () => {
    const specs = [{ key: 'str', min: 3, max: 18 }, { key: 'dex', min: 3, max: 18 }]
    const values = rollLocalAbilitiesForSchema(specs, 24)
    const total = values.reduce((s, v) => s + v, 0)
    expect(total).toBe(24)
  })

  it('rerollAttributeValue rolls the formula within its range (keep-even-if-worse)', () => {
    for (let i = 0; i < 40; i += 1) {
      const v = rerollAttributeValue({ min: 25, max: 45, roll: '2d10+25' })
      expect(v).toBeGreaterThanOrEqual(27)
      expect(v).toBeLessThanOrEqual(45)
    }
  })

  it('rerollAttributeValue without a formula stays within [min, max]', () => {
    for (let i = 0; i < 40; i += 1) {
      const v = rerollAttributeValue({ min: 3, max: 18 })
      expect(v).toBeGreaterThanOrEqual(3)
      expect(v).toBeLessThanOrEqual(18)
    }
  })

  it('classSkillFill derives values from the governing characteristic', () => {
    const out = classSkillFill(
      ['Awareness', 'Acrobatics'],
      { Awareness: { base: 0, formula: 'per' }, Acrobatics: { base: 5, formula: 'ag' } },
      { per: 38, ag: 31 },
    )
    expect(out).toEqual([{ name: 'Awareness', value: 38 }, { name: 'Acrobatics', value: 31 }])
  })

  it('classSkillFill falls back to base when the attribute is missing', () => {
    const out = classSkillFill(['Awareness'], { Awareness: { base: 7, formula: 'per' } }, {})
    expect(out).toEqual([{ name: 'Awareness', value: 7 }])
  })
})
