import type { CharacterCard } from '@/api/types'

export interface RuleAttrSpec {
  key: string
  name?: string
  name_en?: string
  display_name?: string
  min?: number
  max?: number
  default?: number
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
  specs: Array<{ key: string; min?: number; max?: number }>,
  totalPoints?: number | null,
): number[] {
  if (!specs.length) return []
  const lows = specs.map(spec => Number(spec.min ?? 3))
  const highs = specs.map(spec => Number(spec.max ?? 18))
  const budget = Number(totalPoints || 0)
  if (budget > 0) {
    const minTotal = lows.reduce((sum, value) => sum + value, 0)
    const maxTotal = highs.reduce((sum, value) => sum + value, 0)
    const target = Math.max(minTotal, Math.min(Math.floor(budget), maxTotal))
    const values = [...lows]
    let remaining = target - minTotal
    while (remaining > 0) {
      const eligible: number[] = []
      for (let i = 0; i < specs.length; i += 1) {
        if (values[i]! < highs[i]!) eligible.push(i)
      }
      if (!eligible.length) break
      const pick = eligible[Math.floor(Math.random() * eligible.length)]!
      values[pick] = values[pick]! + 1
      remaining -= 1
    }
    return values
  }
  return specs.map((spec, i) => {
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
  for (const attr of attrs) {
    values[attr.key] = Number(attr.default ?? attr.min ?? 10)
  }
  const target = Number(totalPoints || 0)
  if (target > 0) {
    for (const attr of attrs) values[attr.key] = Number(attr.min ?? 0)
    const minSum = attrs.reduce((s, a) => s + Number(a.min ?? 0), 0)
    const maxSum = attrs.reduce((s, a) => s + Number(a.max ?? a.min ?? 20), 0)
    const clampedTarget = Math.max(minSum, Math.min(target, maxSum))
    let remaining = clampedTarget - minSum
    let guard = attrs.length * 200
    while (remaining > 0 && guard-- > 0) {
      let moved = false
      for (const attr of attrs) {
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
  standing_portrait?: { kind: 'upload'; asset_id: string } | null
  standing_portrait_expressions?: Record<string, { kind: 'upload'; asset_id: string }> | null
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
    ...(params.standing_portrait !== undefined ? { standing_portrait: params.standing_portrait } : {}),
    ...(params.standing_portrait_expressions !== undefined ? { standing_portrait_expressions: params.standing_portrait_expressions } : {}),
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
    standing_portrait: ((rec.standing_portrait || sheet.standing_portrait || null) as { kind: 'upload'; asset_id: string } | null),
    standing_portrait_expressions: ((rec.standing_portrait_expressions || sheet.standing_portrait_expressions || {}) as Record<string, { kind: 'upload'; asset_id: string }>),
    voice_profile: String(rec.voice_profile || sheet.voice_profile || ''),
    roleplay_profile: (rec.roleplay_profile || sheet.roleplay_profile || null) as Record<string, unknown> | null,
  }
}
