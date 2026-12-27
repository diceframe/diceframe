import type { CharacterCard } from '@/api/types'

export interface RuleAttrSpec {
  key: string
  name?: string
  name_en?: string
  display_name?: string
  min?: number
  max?: number
  default?: number
  /** Per-attribute roll formula, e.g. "2d10+25" — honored by the suggest/roller fills. */
  roll?: string
}

/** Parses and rolls a simple dice formula like "2d10+25"; null when unparseable. */
export function rollDiceFormula(spec: string | undefined | null): number | null {
  const m = /^\s*(\d+)\s*d\s*(\d+)\s*(?:([+-])\s*(\d+))?\s*$/i.exec(String(spec ?? ''))
  if (!m) return null
  const count = Math.max(1, Math.min(40, Number(m[1])))
  const sides = Math.max(2, Number(m[2]))
  let total = 0
  for (let i = 0; i < count; i += 1) total += Math.floor(Math.random() * sides) + 1
  if (m[3] === '+') total += Number(m[4])
  else if (m[3] === '-') total -= Number(m[4])
  return total
}

/** Re-roll ONE attribute (book method: keep the new result even if worse).
 *  Roll-formula attributes roll their formula; others roll uniformly in [min, max]. */
export function rerollAttributeValue(spec: { min?: number; max?: number; roll?: string }): number {
  const min = Number(spec.min ?? 1)
  const max = Number(spec.max ?? 20)
  const formula = rollDiceFormula(spec.roll)
  const value = formula !== null
    ? formula
    : (max >= min ? Math.floor(Math.random() * (max - min + 1)) + min : min)
  return Math.max(min, Math.min(max, value))
}

/** Fill skills from a class pool: value = governing characteristic (the base
 *  lookup's `formula` is an attribute key, mirroring the engine's
 *  skill_base_value_for derived path), falling back to the static base. */
export function classSkillFill(
  pool: string[],
  baseLookup: Record<string, { base?: number; formula?: string } | undefined>,
  attributes: Record<string, number>,
): Array<{ name: string; value: number }> {
  return pool.map(name => {
    const entry = baseLookup?.[name]
    let value = Number(entry?.base ?? 20)
    if (entry?.formula) {
      const attrVal = Number(attributes?.[entry.formula])
      if (Number.isFinite(attrVal)) value = attrVal
    }
    return { name, value: Math.max(0, Math.min(99, value)) }
  })
}

/** Parse a roll-range key like "1-5", "6–10" (en dash), "2–3", or "10". */
function parseRollRange(key: string): [number, number] | null {
  const ranged = /^\s*(\d+)\s*[-–]\s*(\d+)\s*$/.exec(key)
  if (ranged) return [Number(ranged[1]), Number(ranged[2])]
  const single = /^\s*(\d+)\s*$/.exec(key)
  if (single) return [Number(single[1]), Number(single[1])]
  return null
}

/** Look up a value in a d10 band table ({"1-5": 2, "6-10": 3}) by roll. */
export function rollInBand(
  band: Record<string, number> | null | undefined, roll: number,
): number | null {
  if (!band) return null
  for (const [key, value] of Object.entries(band)) {
    const range = parseRollRange(String(key))
    if (range && roll >= range[0] && roll <= range[1]) return Number(value)
  }
  return null
}

/** Adjacent tiles on the Origin Path chart: the same tile or an immediately
 *  neighboring one (list order proxies the printed columns — every row carries
 *  six tiles in print order). `prevIndex == null` = the starting row (free). */
export function originAdjacent(prevIndex: number | null | undefined, nextIndex: number): boolean {
  if (prevIndex === null || prevIndex === undefined) return true
  return Math.abs(prevIndex - nextIndex) <= 1
}

/** Source matching for chart modifiers: every "/"- or paren-split token of the
 *  source must appear in one of the picked origin strings ("Tainted/Insane"
 *  requires both tokens; "Fortune (Motivation)" reduces to "Fortune"). */
export function originSourceMatches(source: string, picked: string[]): boolean {
  const primary = String(source).split(' (')[0]
  const tokens = primary.split('/').map(t => t.trim().toLowerCase()).filter(Boolean)
  if (!tokens.length) return false
  return tokens.every(tok => picked.some(p => p.toLowerCase().includes(tok)))
}

/** Starting Wounds = 2×Toughness Bonus (the hp_formula's floor(t/10) doubled)
 *  + the home-world modifier roll ("1d5+2" etc.) + 1 for Endurance motivation.
 *  Mirrors the template's wounds_composition text. */
export function startingWounds(
  toughness: number, woundsModifier: string | undefined, endurance: boolean,
): { base: number; modifier: number; total: number } {
  const base = 2 * Math.max(0, Math.floor((Number(toughness) || 0) / 10))
  const modifier = woundsModifier ? (rollDiceFormula(woundsModifier) ?? 0) : 0
  return { base, modifier, total: base + modifier + (endurance ? 1 : 0) }
}

/** Profit Factor: d10 table row (rolls "1", "2–3", …) + modifier deltas whose
 *  sources match the picked origins. */
export function profitFactorRoll(
  table: Array<Record<string, unknown>> | null | undefined,
  modifiers: Array<Record<string, unknown>> | null | undefined,
  picked: string[],
  roll: number,
): { profit_factor: number; ship_points: number | null; reading: string; delta: number } | null {
  if (!table?.length) return null
  for (const row of table) {
    const range = parseRollRange(String(row.roll ?? ''))
    if (!range || roll < range[0] || roll > range[1]) continue
    const delta = (modifiers ?? [])
      .filter(m => originSourceMatches(String(m.source ?? ''), picked))
      .reduce((acc, m) => acc + Number(m.delta ?? 0), 0)
    const sp = row.ship_points
    return {
      profit_factor: Number(row.profit_factor ?? 0),
      ship_points: sp == null ? null : Number(sp),
      reading: String(row.reading ?? ''),
      delta,
    }
  }
  return null
}

/** Heirloom: d100 table ("01–20" etc.) → item description. */
export function heirloomRoll(
  table: Array<Record<string, unknown>> | null | undefined, roll: number,
): string | null {
  if (!table?.length) return null
  for (const row of table) {
    const range = parseRollRange(String(row.roll ?? ''))
    if (range && roll >= range[0] && roll <= range[1]) return String(row.item ?? '')
  }
  return null
}

export interface EquipmentRow {
  name: string
  type: 'weapon' | 'armor' | 'item'
  damage: number
  damage_dice?: string
  slot: 'main_hand' | 'off_hand' | 'armor' | 'head' | 'none'
  quality: string
}

export interface InventoryRow {
  name: string
  qty: number
  effect: string
}

export interface SchemaBudgetStatus {
  attrSum: number
  attrTotal: number | null
  attrOverBudget: boolean
  outOfRangeKeys: string[]
  skillCount: number
  maxSkills: number
  skillOverCount: boolean
  skillPointsSpent: number
  skillPointsBudget: number | null
  skillOverBudget: boolean
  valid: boolean
}

export function rollLocalAbilitiesForSchema(
  specs: Array<{ key: string; min?: number; max?: number; roll?: string }>,
  totalPoints?: number | null,
): number[] {
  if (!specs.length) return []
  const lows = specs.map(spec => Number(spec.min ?? 3))
  const highs = specs.map(spec => Number(spec.max ?? 18))
  // Per-attribute roll formulas ("2d10+25") win over the budget distribution —
  // a ruleset whose attributes declare rolls is rolled, not spread.
  const formulas = specs.map(spec => rollDiceFormula(spec.roll))
  const clamp = (i: number, v: number) => Math.max(lows[i]!, Math.min(highs[i]!, v))
  const budget = Number(totalPoints || 0)
  if (budget > 0) {
    const values = specs.map((_, i) => (formulas[i] !== null ? clamp(i, formulas[i]!) : lows[i]!))
    const freeIdx = specs.map((_, i) => i).filter(i => formulas[i] === null)
    if (freeIdx.length) {
      const minTotal = freeIdx.reduce((s, i) => s + lows[i]!, 0)
      const maxTotal = freeIdx.reduce((s, i) => s + highs[i]!, 0)
      const rolledSum = specs.reduce(
        (s, _, i) => s + (formulas[i] !== null ? clamp(i, formulas[i]!) : 0), 0)
      const target = Math.max(minTotal, Math.min(Math.max(0, Math.floor(budget) - rolledSum), maxTotal))
      let remaining = target - minTotal
      while (remaining > 0) {
        const eligible = freeIdx.filter(i => values[i]! < highs[i]!)
        if (!eligible.length) break
        const pick = eligible[Math.floor(Math.random() * eligible.length)]!
        values[pick] = values[pick]! + 1
        remaining -= 1
      }
    }
    return values
  }
  return specs.map((_, i) => {
    if (formulas[i] !== null) return clamp(i, formulas[i]!)
    const lo = lows[i]!
    const hi = highs[i]!
    if (hi <= lo) return lo
    if (lo >= 1 && hi <= 20) {
      const dice = Array.from({ length: 4 }, () => Math.floor(Math.random() * 6) + 1).sort((a, b) => b - a)
      return Math.max(lo, Math.min(hi, dice[0]! + dice[1]! + dice[2]!))
    }
    return Math.floor(Math.random() * (hi - lo + 1)) + lo
  })
}

export function suggestAttributesFromSchema(attrs: RuleAttrSpec[], totalPoints?: number | null): Array<{ key: string; value: number }> {
  if (!attrs.length) return []
  const values: Record<string, number> = {}
  const rolled = new Set<string>()
  for (const attr of attrs) {
    const formula = rollDiceFormula(attr.roll)
    if (formula !== null) {
      // Roll-formula attributes roll within [min, max]; the point budget never
      // touches them (the book's roll method has no allocation budget).
      values[attr.key] = Math.max(Number(attr.min ?? formula), Math.min(Number(attr.max ?? formula), formula))
      rolled.add(attr.key)
    } else {
      values[attr.key] = Number(attr.default ?? attr.min ?? 10)
    }
  }
  const target = Number(totalPoints || 0)
  if (target > 0) {
    const spreadable = attrs.filter(a => !rolled.has(a.key))
    for (const attr of spreadable) values[attr.key] = Number(attr.min ?? 0)
    const minSum = spreadable.reduce((s, a) => s + Number(a.min ?? 0), 0)
    const maxSum = spreadable.reduce((s, a) => s + Number(a.max ?? a.min ?? 20), 0)
    const clampedTarget = Math.max(minSum, Math.min(target, maxSum))
    let remaining = clampedTarget - minSum
    let guard = spreadable.length * 200 + 200
    while (remaining > 0 && guard-- > 0) {
      let moved = false
      for (const attr of spreadable) {
        const cap = Number(attr.max ?? values[attr.key])
        if (remaining <= 0) break
        if (values[attr.key] < cap) {
          values[attr.key] += 1
          remaining -= 1
          moved = true
        }
      }
      if (!moved) break
    }
  }
  return attrs.map(a => ({ key: a.key, value: values[a.key] }))
}

export function validateCharacterSchemaBudget(params: {
  attrs: Array<{ key: string; value: number }>
  ruleAttrs: RuleAttrSpec[]
  attrTotal: number | null
  skills: Array<{ name: string; value: number }>
  maxSkills?: number
  maxSkillValue?: number
  skillPointsBudget?: number | null
}): SchemaBudgetStatus {
  const attrMap = new Map(params.attrs.map(a => [a.key, Number(a.value) || 0]))
  const attrSum = params.ruleAttrs.length
    ? params.ruleAttrs.reduce((sum, spec) => sum + (attrMap.get(spec.key) ?? 0), 0)
    : params.attrs.reduce((sum, a) => sum + (Number(a.value) || 0), 0)

  const outOfRangeKeys: string[] = []
  for (const spec of params.ruleAttrs) {
    const val = attrMap.get(spec.key)
    if (val === undefined) continue
    if (spec.min !== undefined && val < spec.min) outOfRangeKeys.push(spec.key)
    else if (spec.max !== undefined && val > spec.max) outOfRangeKeys.push(spec.key)
  }

  const attrTotal = params.attrTotal && params.attrTotal > 0 ? params.attrTotal : null
  const attrOverBudget = attrTotal !== null && attrSum > attrTotal

  const namedSkills = params.skills.filter(s => s.name.trim())
  const maxSkills = Number(params.maxSkills || 0)
  const skillOverCount = maxSkills > 0 && namedSkills.length > maxSkills
  const skillPointsSpent = namedSkills.reduce((sum, s) => sum + Math.max(0, Number(s.value) || 0), 0)
  const skillPointsBudget = params.skillPointsBudget && params.skillPointsBudget > 0 ? params.skillPointsBudget : null
  const skillOverBudget = skillPointsBudget !== null && skillPointsSpent > skillPointsBudget
  const maxSkillVal = Number(params.maxSkillValue || 0)
  const skillValExceeded = maxSkillVal > 0 && namedSkills.some(s => Number(s.value) > maxSkillVal)

  return {
    attrSum,
    attrTotal,
    attrOverBudget,
    outOfRangeKeys,
    skillCount: namedSkills.length,
    maxSkills,
    skillOverCount,
    skillPointsSpent,
    skillPointsBudget,
    skillOverBudget: skillOverBudget || skillValExceeded,
    valid: !attrOverBudget && !outOfRangeKeys.length && !skillOverCount && !skillOverBudget && !skillValExceeded,
  }
}

export function parseEquipmentList(raw: unknown): EquipmentRow[] {
  if (!Array.isArray(raw)) return []
  return raw.map((entry): EquipmentRow => {
    if (typeof entry === 'string') {
      return { name: entry, type: 'weapon', damage: 0, slot: 'main_hand', quality: 'common' }
    }
    const r = (entry && typeof entry === 'object' ? entry : {}) as Record<string, unknown>
    const rawType = String(r.type || 'weapon')
    const type: EquipmentRow['type'] = rawType === 'armor' || rawType === 'item' ? rawType : 'weapon'
    const rawSlot = String(r.slot || 'main_hand')
    const slot: EquipmentRow['slot'] =
      rawSlot === 'off_hand' || rawSlot === 'armor' || rawSlot === 'head' || rawSlot === 'none' ? rawSlot : 'main_hand'
    return {
      name: String(r.name || ''),
      type,
      damage: Number(r.damage) || 0,
      ...(r.damage_dice ? { damage_dice: String(r.damage_dice) } : {}),
      slot,
      quality: String(r.quality || 'common'),
    }
  }).filter(row => row.name.trim())
}

export function parseInventoryList(raw: unknown): InventoryRow[] {
  if (!Array.isArray(raw)) return []
  return raw.map((entry): InventoryRow => {
    if (typeof entry === 'string') return { name: entry, qty: 1, effect: '' }
    const r = (entry && typeof entry === 'object' ? entry : {}) as Record<string, unknown>
    return {
      name: String(r.name || ''),
      qty: Math.max(1, Number(r.qty ?? r.quantity ?? 1) || 1),
      effect: String(r.effect || r.description || ''),
    }
  }).filter(row => row.name.trim())
}

const NSFW_TAGS = new Set(['nsfw', '18+', 'r18', 'r-18', 'adult', 'explicit', 'erotica'])

export function isNsfwCard(card: CharacterCard | Record<string, unknown>): boolean {
  const rec = card as Record<string, unknown>
  if (rec.nsfw === true || rec.nsfw_warning === true) return true
  const rating = String(rec.content_rating || '').toLowerCase()
  if (rating === 'nsfw' || rating === 'explicit' || rating === 'adult' || rating === 'r18') return true
  const tags = Array.isArray(rec.tags) ? rec.tags : []
  return tags.some(tag => NSFW_TAGS.has(String(tag || '').trim().toLowerCase()))
}

export function buildCardPayload(params: {
  character_name: string
  race?: string
  class?: string
  background?: string
  gold: number
  portrait: unknown
  voice_profile: string
  roleplay_profile: unknown
  profile?: Record<string, string>
  attrs: Array<{ key: string; value: number }>
  skills: Array<{ name: string; value: number }>
  equipment: EquipmentRow[]
  inventory: InventoryRow[]
}): Record<string, unknown> {
  const attributes: Record<string, number> = {}
  for (const row of params.attrs) {
    if (row.key.trim()) attributes[row.key.trim()] = Number(row.value) || 0
  }
  const skills = params.skills
    .filter(s => s.name.trim())
    .map(s => ({ name: s.name.trim(), value: Number(s.value) || 0 }))
  const equipment = params.equipment
    .filter(it => it.name.trim())
    .map(it => ({
      name: it.name.trim(),
      type: it.type || 'weapon',
      damage: Number(it.damage) || 0,
      ...(it.damage_dice?.trim() ? { damage_dice: it.damage_dice.trim() } : {}),
      slot: it.slot || 'main_hand',
      quality: it.quality || 'common',
    }))
  const inventory = params.inventory
    .filter(it => it.name.trim())
    .map(it => ({ name: it.name.trim(), qty: Math.max(1, Number(it.qty) || 1), effect: it.effect.trim() }))

  return {
    character_name: params.character_name.trim(),
    race: params.race || '',
    class: params.class || '',
    background: params.background || '',
    gold: params.gold,
    portrait: params.portrait,
    voice_profile: params.voice_profile || '',
    roleplay_profile: params.roleplay_profile,
    ...(params.profile ? { profile: params.profile } : {}),
    ...(Object.keys(attributes).length ? { attributes } : {}),
    ...(skills.length ? { skills } : {}),
    ...(equipment.length ? { equipment } : {}),
    ...(inventory.length ? { inventory } : {}),
  }
}

export function extractCardEditorFields(card: CharacterCard) {
  const rec = card as unknown as Record<string, unknown>
  const sheet = (rec.character_sheet && typeof rec.character_sheet === 'object' ? rec.character_sheet : {}) as Record<string, unknown>
  const attrs = (sheet.attributes || rec.attributes || {}) as Record<string, unknown>
  const rawSkills = Array.isArray(sheet.skills) ? sheet.skills : Array.isArray(rec.skills) ? rec.skills : []
  return {
    attrs: Object.entries(attrs).map(([key, val]) => ({ key, value: Number(val) || 0 })),
    skills: rawSkills.map(s =>
      typeof s === 'string'
        ? { name: s, value: 0 }
        : { name: String((s as Record<string, unknown>).name || ''), value: Number((s as Record<string, unknown>).value || 0) },
    ),
    gold: Number((sheet.currency as Record<string, unknown> | undefined)?.amount ?? sheet.gold ?? rec.gold ?? 0),
    equipment: parseEquipmentList(sheet.equipment ?? rec.equipment),
    inventory: parseInventoryList(sheet.inventory ?? rec.inventory),
    portrait: (card.portrait || sheet.portrait || null) as CharacterCard['portrait'] | null,
    voice_profile: String(rec.voice_profile || sheet.voice_profile || ''),
    roleplay_profile: (rec.roleplay_profile || sheet.roleplay_profile || null) as Record<string, unknown> | null,
  }
}
