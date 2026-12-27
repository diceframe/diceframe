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

/** One parsed entry from a career's book-faithful Rank-1 skill package. */
export interface BookSkill {
  name: string
  /** Governing-characteristic abbreviation from the package ("Int", "Fel"). */
  characteristic?: string
}

/** Parse a book package string — "Command (Fel), Common Lore (Imperium) (Int),
 *  Speak Language (High Gothic, Low Gothic) (Int)" — into sheet entries.
 *  Trailing parens matching an attribute key are the governing characteristic;
 *  other parens are descriptors that ride along in the name; a comma-list
 *  descriptor (Speak Language's two languages) splits into one entry each. */
export function parseStartingSkillsBook(text: string, attrKeys: string[]): BookSkill[] {
  const keys = new Set(attrKeys.map(k => String(k).toLowerCase()))
  const items: string[] = []
  let depth = 0
  let cur = ''
  for (const ch of String(text ?? '')) {
    if (ch === '(') depth += 1
    else if (ch === ')') depth -= 1
    if (ch === ',' && depth === 0) {
      items.push(cur)
      cur = ''
    } else {
      cur += ch
    }
  }
  if (cur.trim()) items.push(cur)
  const out: BookSkill[] = []
  for (const rawItem of items) {
    const item = rawItem.trim()
    if (!item) continue
    const groups = [...item.matchAll(/\(([^()]*)\)/g)].map(m => m[1])
    let characteristic: string | undefined
    let body = item
    if (groups.length) {
      const last = groups[groups.length - 1]
      if (keys.has(last.trim().toLowerCase())) {
        characteristic = last.trim()
        body = body.slice(0, body.lastIndexOf(`(${last})`)).trim()
      }
    }
    const descriptors = body.match(/\(([^()]*)\)/g)?.map(m => m.slice(1, -1).trim()) ?? []
    const base = body.replace(/\s*\([^()]*\)/g, '').trim()
    // a comma-list descriptor (Speak Language's languages) → one entry each
    const multi = descriptors.find(d => d.includes(','))
    if (multi) {
      const others = descriptors.filter(d => d !== multi)
      for (const lang of multi.split(',').map(s => s.trim()).filter(Boolean)) {
        const all = [...others, lang]
        out.push({ name: all.length ? `${base} (${all.join(', ')})` : base, characteristic })
      }
      continue
    }
    out.push({
      name: descriptors.length ? `${base} (${descriptors.join(', ')})` : base,
      characteristic,
    })
  }
  return out
}

/** Fill the sheet from a career's book package: each skill's value = its
 *  governing characteristic's current value (the book's derived path), falling
 *  back to the base lookup (underscore/space-insensitive) and then a neutral
 *  20. Descriptors ride along in the skill name — "Common Lore (Imperium)". */
export function bookSkillFill(
  text: string,
  attrKeys: string[],
  attributes: Record<string, number>,
  baseLookup?: Record<string, { base?: number; formula?: string }>,
): Array<{ name: string; value: number }> {
  const norm = (s: string) => s.toLowerCase().replace(/[_\s]+/g, ' ').trim()
  return parseStartingSkillsBook(text, attrKeys).map(sk => {
    let value = 20
    if (sk.characteristic) {
      const v = Number(attributes?.[sk.characteristic.toLowerCase()])
      if (Number.isFinite(v)) value = v
    }
    if (value === 20 && baseLookup) {
      const base = sk.name.split('(')[0]!.trim()
      const entry = Object.entries(baseLookup).find(([k]) => norm(k) === norm(base))
      if (entry) {
        const def = entry[1]
        if (def.formula) {
          const av = Number(attributes?.[def.formula])
          if (Number.isFinite(av)) value = av
        } else if (def.base != null) {
          value = def.base
        }
      }
    }
    return { name: sk.name, value: Math.max(0, Math.min(99, value)) }
  })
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
