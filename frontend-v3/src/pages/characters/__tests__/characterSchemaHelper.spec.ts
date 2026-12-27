import { describe, expect, it } from 'vitest'
import {
  bookSkillFill,
  classSkillFill,
  isNsfwCard,
  parseEquipmentList,
  parseInventoryList,
  parseStartingSkillsBook,
  rerollAttributeValue,
  rollDiceFormula,
  rollLocalAbilitiesForSchema,
  suggestAttributesFromSchema,
  validateCharacterSchemaBudget,
} from '../characterSchemaHelper'
import {
  heirloomRoll,
  originAdjacent,
  originSourceMatches,
  parseTileChoices,
  profitFactorRoll,
  rollInBand,
  startingWounds,
} from '../characterOriginHelper'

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

  it('rollInBand resolves hyphen, en-dash, and single-number ranges', () => {
    expect(rollInBand({ '1-5': 2, '6-10': 3 }, 1)).toBe(2)
    expect(rollInBand({ '1-5': 2, '6–10': 3 }, 7)).toBe(3)
    expect(rollInBand({ '10': 4 }, 10)).toBe(4)
    expect(rollInBand({ '1-5': 2 }, 9)).toBeNull()
    expect(rollInBand(null, 3)).toBeNull()
  })

  it('startingWounds = 2×TB + modifier roll + Endurance bonus', () => {
    const w = startingWounds(35, '1d5+2', false)
    expect(w.base).toBe(6)
    expect(w.modifier).toBeGreaterThanOrEqual(3)
    expect(w.modifier).toBeLessThanOrEqual(7)
    expect(w.total).toBe(w.base + w.modifier)
    const e = startingWounds(35, undefined, true)
    expect(e.base).toBe(6)
    expect(e.modifier).toBe(0)
    expect(e.total).toBe(7)
  })

  it('originSourceMatches requires every slash token and reduces parens', () => {
    expect(originSourceMatches('Fortune (Motivation)', ['Fortune'])).toBe(true)
    expect(originSourceMatches('Tainted/Insane', ['Tainted: Insane'])).toBe(true)
    expect(originSourceMatches('Tainted/Insane', ['Tainted: Mutant'])).toBe(false)
    expect(originSourceMatches('Noble Born (Legacy of Wealth)', ['Noble Born'])).toBe(true)
    expect(originSourceMatches('Fortune (Motivation)', ['Endurance'])).toBe(false)
  })

  it('profitFactorRoll picks the row and applies matching modifiers', () => {
    const table = [
      { roll: '1', profit_factor: 60, ship_points: 30, reading: 'Weak' },
      { roll: '2-3', profit_factor: 50, ship_points: 40, reading: 'Good' },
    ]
    const mods = [{ source: 'Noble Born (Legacy of Wealth)', delta: 1 }]
    const r = profitFactorRoll(table, mods, ['Noble Born'], 2)!
    expect(r.profit_factor).toBe(50)
    expect(r.delta).toBe(1)
    expect(r.ship_points).toBe(40)
    const r2 = profitFactorRoll(table, mods, [], 1)!
    expect(r2.profit_factor).toBe(60)
    expect(r2.delta).toBe(0)
  })

  it('heirloomRoll resolves d100 bands', () => {
    const table = [{ roll: '01-20', item: 'Laspistol' }, { roll: '21-40', item: 'Chainsword' }]
    expect(heirloomRoll(table, 15)).toBe('Laspistol')
    expect(heirloomRoll(table, 30)).toBe('Chainsword')
    expect(heirloomRoll(table, 99)).toBeNull()
  })

  it('originAdjacent allows same/±1 tiles and free starting rows', () => {
    expect(originAdjacent(null, 5)).toBe(true)
    expect(originAdjacent(0, 1)).toBe(true)
    expect(originAdjacent(3, 3)).toBe(true)
    expect(originAdjacent(3, 4)).toBe(true)
    expect(originAdjacent(0, 2)).toBe(false)
    expect(originAdjacent(3, 1)).toBe(false)
  })

  it('parseTileChoices extracts binary, enumerated, characteristic, and free-text choices', () => {
    // binary with a (choice) marker
    const bin = parseTileChoices('+3 Willpower or +3 Agility (choice)')
    expect(bin).toHaveLength(1)
    expect(bin[0]!.options).toEqual(['+3 Willpower', '+3 Agility'])
    // enumerated list — the em-dash trait name rides along in the label
    const list = parseTileChoices('Supremely Connected — Peer (Nobility) plus one additional Peer (Academics, Adeptus Mechanicus, Military)')
    expect(list).toHaveLength(1)
    expect(list[0]!.options).toEqual(['Academics', 'Adeptus Mechanicus', 'Military'])
    expect(list[0]!.label).toContain('Supremely Connected')
    // characteristic pick with a flat bonus
    const chr = parseTileChoices('Fit For Purpose — may increase one Characteristic of choice by +3', ['Toughness', 'Agility'])
    expect(chr).toHaveLength(1)
    expect(chr[0]!.options).toEqual(['Toughness', 'Agility'])
    expect(chr[0]!.bonus).toBe(3)
    // "defined by player and GM" → free text (the parenthetical "or" is description)
    const free = parseTileChoices('Vendetta — powerful enemies (rival noble house or powerful group), defined by player and GM')
    expect(free).toHaveLength(1)
    expect(free[0]!.freeText).toBe(true)
    // "Hatred (choose one)" → free text
    expect(parseTileChoices('Hatred (choose one)')[0]!.freeText).toBe(true)
    // two grants separated by a semicolon → two choices
    const two = parseTileChoices('Unremarkable or Resistance (Fear) (choice); +3 Willpower or +3 Agility (choice)')
    expect(two).toHaveLength(2)
    // no choice signal → nothing
    expect(parseTileChoices('Etiquette — +10 Interaction Skill Tests with high authority')).toHaveLength(0)
  })

  it('parseStartingSkillsBook keeps descriptors and splits multi-language entries', () => {
    const rt = 'Command (Fel), Commerce (Fel), Charm (Fel), Common Lore (Imperium) (Int), Evaluate (Int), Literacy (Int), Scholastic Lore (Astromancy) (Int), Speak Language (High Gothic, Low Gothic) (Int)'
    const keys = ['ws', 'bs', 's', 't', 'ag', 'int', 'per', 'wp', 'fel']
    const out = parseStartingSkillsBook(rt, keys)
    expect(out).toHaveLength(9) // 8 skills; Speak Language = two language entries
    expect(out[0]).toEqual({ name: 'Command', characteristic: 'Fel' })
    const cl = out.find(s => s.name === 'Common Lore (Imperium)')
    expect(cl?.characteristic).toBe('Int')
    expect(out.filter(s => s.name.startsWith('Speak Language')).map(s => s.name))
      .toEqual(['Speak Language (High Gothic)', 'Speak Language (Low Gothic)'])
    // no characteristic in the package → descriptor rides the name, char undefined
    expect(parseStartingSkillsBook('Some Skill (Descriptor)', keys))
      .toEqual([{ name: 'Some Skill (Descriptor)', characteristic: undefined }])
  })

  it('bookSkillFill values from the governing characteristic and falls back to the lookup', () => {
    const attrs = { int: 33, fel: 38 }
    const out = bookSkillFill('Command (Fel), Common Lore (Imperium) (Int)', ['int', 'fel'], attrs, {
      command: { base: 5, formula: 'fel' },
      common_lore: { base: 5, formula: 'int' },
    })
    expect(out).toEqual([
      { name: 'Command', value: 38 },
      { name: 'Common Lore (Imperium)', value: 33 },
    ])
    // lookup fallback when the package names no characteristic (underscore-insensitive)
    const fb = bookSkillFill('Evaluate', ['int'], { int: 30 }, { evaluate: { base: 5, formula: 'int' } })
    expect(fb).toEqual([{ name: 'Evaluate', value: 30 }])
  })
})
