import type { CharacterItem, GameDetail, PlayerSeat } from '@/api/types'
import { englishAttrKey, localizeAttrKey } from '@/lib/ruleDisplay'
import {
  buildDossierAttrs,
  buildDossierFacts,
  buildDossierResources,
  resolveServerLevel,
  type DossierAttr,
  type DossierFact,
  type DossierResource,
} from './characterDossier'

type JsonObj = Record<string, unknown>

export interface FullDossierSaveRow {
  key: string
  label: string
  bonus: string
  proficient: boolean
}

export interface FullDossierSkillRow {
  key: string
  label: string
  ability: string
  bonus: string
  proficient: boolean
  expertise: boolean
}

export interface FullDossierGenericSkill {
  name: string
  value?: number
  effect: string
}

export interface FullDossierClassFeature {
  id: string
  name: string
  summary: string
  detail: string
}

export interface FullDossierSpellSlot {
  level: string
  current: number
  max: number
}

export interface FullDossierFeatSpell {
  feat: string
  ability: string
  cantrips: string[]
  spell: string
  freeCastUsed: boolean
}

export interface FullDossierBuildMeta {
  species: string
  background: string
  classes: string[]
  feats: string[]
  size: string
  alignment: string
  proficiencies: {
    armor: string[]
    weapons: string[]
    tools: string[]
    languages: string[]
  }
}

export interface FullDossierSpellcasting {
  hasSpells: boolean
  abilityLabel: string
  attackBonus: string
  saveDc: string
  slots: FullDossierSpellSlot[]
  cantrips: string[]
  preparedSpells: string[]
  featSpells: FullDossierFeatSpell[]
}

export interface FullDossierProfile {
  pronouns: string
  appearance: string
  personality: string
  backstory: string
  ideals: string
  bonds: string
  flaws: string
  notes: string
  voiceProfile: string
  roleplaySpeechStyles: string[]
  roleplayCatchphrase: string
  roleplaySocialTendency: string
  roleplaySampleLines: string
}

export interface FullDossierModel {
  isAuthoritative: boolean
  level: number | null
  xp: number | null
  subtitleParts: string[]
  hp: number
  maxHp: number
  tempHp: number
  proficiencyBonus: number | null
  facts: DossierFact[]
  abilities: DossierAttr[]
  saves: FullDossierSaveRow[]
  rulesetSkills: FullDossierSkillRow[]
  genericSkills: FullDossierGenericSkill[]
  resources: DossierResource[]
  conditions: string[]
  permanentModifiers: Array<{ id: string; name: string; summary: string }>
  buildMeta: FullDossierBuildMeta
  classFeatures: FullDossierClassFeature[]
  equipment: CharacterItem[]
  inventory: CharacterItem[]
  keyItems: CharacterItem[]
  spellcasting: FullDossierSpellcasting
  profile: FullDossierProfile
}

function asObj(val: unknown): JsonObj {
  return val && typeof val === 'object' && !Array.isArray(val) ? (val as JsonObj) : {}
}

function asArr<T = unknown>(val: unknown): T[] {
  return Array.isArray(val) ? (val as T[]) : []
}

function asNum(val: unknown): number | null {
  if (typeof val === 'number' && Number.isFinite(val)) return val
  if (typeof val === 'string' && val.trim() !== '' && Number.isFinite(Number(val))) return Number(val)
  return null
}

function fmtSigned(n: number): string {
  return n >= 0 ? `+${n}` : String(n)
}

function readableRef(raw: unknown): string {
  const s = String(raw || '').trim()
  if (!s) return ''
  const tail = s.includes(':') ? s.split(':').at(-1) || s : s
  return tail.replaceAll('_', ' ')
}

function localizeRefOrSkill(raw: unknown, t: (key: string) => string): string {
  const s = String(raw || '').trim()
  if (!s) return ''
  const tail = (s.includes(':') ? s.split(':').at(-1) || s : s).trim()
  const key = `dossierTerm_${tail}`
  const translated = t(key)
  if (translated && translated !== key) return translated
  return readableRef(tail)
}

export function buildFullDossierModel(
  player: PlayerSeat,
  game: GameDetail,
  t: (key: string) => string,
  options?: {
    ruleAttrs?: Array<Record<string, unknown>>
    preferEnglish?: boolean
    locale?: string
  },
): FullDossierModel {
  const sheet = asObj(player.character_sheet)
  const canonical = asObj(sheet.ruleset_character)
  const isAuthoritative = Object.keys(canonical).length > 0
  const build = asObj(canonical.build)
  const canonicalResources = asObj(canonical.resources)
  const derived = asObj(canonical.derived)
  const profs = asObj(canonical.proficiencies)
  const spellcastingObj = asObj(canonical.spellcasting)
  const classMagic = asObj(spellcastingObj.class)
  const progression = asObj(canonical.progression)
  const canonicalProfile = asObj(canonical.profile)

  const level = resolveServerLevel(player, game)
  const xp = asNum(progression.xp ?? sheet.xp)

  const subtitleParts: string[] = []
  const raceText = String(sheet.race || '').trim() || localizeRefOrSkill(build.species_ref, t)
  const classText = String(sheet.class || '').trim()
  if (raceText) subtitleParts.push(raceText)
  if (classText) subtitleParts.push(classText)
  if (!subtitleParts.length) {
    const summarySub = game.table_surface?.actor_summaries?.[player.user_id]?.subtitle
    if (summarySub) subtitleParts.push(...summarySub.split('/').map(s => s.trim()).filter(Boolean))
  }

  const hp = asNum(canonicalResources.hp ?? sheet.hp) ?? 0
  const maxHp = asNum(canonicalResources.max_hp ?? sheet.max_hp) ?? 0
  const tempHp = Math.max(0, asNum(canonicalResources.temp_hp ?? sheet.temp_hp ?? sheet.temporary_hp) ?? 0)
  const proficiencyBonus = asNum(derived.proficiency_bonus)

  const facts = buildDossierFacts(player, game, t)
  const abilities = buildDossierAttrs(player, game, t, options)

  // Saving throws: strictly driven by server-projected derived.saving_throws or proficiencies.saving_throw_refs
  const derivedSaves = asObj(derived.saving_throws)
  const saveRefSet = new Set(
    asArr<string>(profs.saving_throw_refs).map(r => (r.includes(':') ? r.split(':').at(-1) || r : r).toLowerCase()),
  )
  const saveKeys = Object.keys(derivedSaves).length
    ? Object.keys(derivedSaves)
    : (saveRefSet.size > 0 ? Object.keys(asObj(canonical.abilities)) : [])
  const saves: FullDossierSaveRow[] = saveKeys
    .map((key) => {
      const k = key.toLowerCase()
      const bonusNum = asNum(derivedSaves[key])
      if (bonusNum === null && !saveRefSet.has(k)) return null
      const localized = localizeAttrKey(k, t, options?.ruleAttrs, options?.locale)
      const label = options?.preferEnglish ? englishAttrKey(k, options?.ruleAttrs) : localized
      return {
        key: k,
        label,
        bonus: bonusNum !== null ? fmtSigned(bonusNum) : '—',
        proficient: saveRefSet.has(k),
      }
    })
    .filter((row): row is FullDossierSaveRow => Boolean(row))

  // Ruleset skills: strictly driven by server-projected proficiencies.skill_values / skill_parts / skill_refs
  const skillValues = asObj(profs.skill_values)
  const skillParts = asObj(profs.skill_parts)
  const skillRefSet = new Set(
    asArr<string>(profs.skill_refs).map(r => (r.includes(':') ? r.split(':').at(-1) || r : r).toLowerCase()),
  )
  const skillKeys = [...new Set([...Object.keys(skillValues), ...Object.keys(skillParts), ...skillRefSet])]
  const rulesetSkills: FullDossierSkillRow[] = skillKeys
    .map((key) => {
      const k = key.toLowerCase()
      const part = asObj(skillParts[key] ?? skillParts[k])
      const valNum = asNum(skillValues[key] ?? skillValues[k])
      const contribution = asNum(part.contribution)
      const pb = proficiencyBonus ?? 0
      const expertise = contribution !== null && pb > 0 && contribution >= pb * 2
      const proficient = expertise || skillRefSet.has(k) || (contribution !== null && pb > 0 && contribution >= pb)
      const abilityRaw = String(part.ability || '').trim()
      return {
        key: k,
        label: localizeRefOrSkill(k, t),
        ability: abilityRaw ? englishAttrKey(abilityRaw, options?.ruleAttrs) : '',
        bonus: valNum !== null ? fmtSigned(valNum) : '—',
        proficient,
        expertise,
      }
    })
    .sort((a, b) => a.label.localeCompare(b.label, options?.locale || undefined))

  const genericSkills: FullDossierGenericSkill[] = asArr(sheet.skills).map((raw) => {
    if (typeof raw === 'string') return { name: raw, effect: '' }
    const obj = asObj(raw)
    const val = asNum(obj.value)
    return {
      name: String(obj.name || '').trim(),
      ...(val !== null ? { value: val } : {}),
      effect: String(obj.effect || '').trim(),
    }
  }).filter(s => Boolean(s.name))

  // Merge standard dossier resources with server-projected class_resources (deduped by key/label)
  const baseResources = buildDossierResources(player, game, t)
  const seenRes = new Set(baseResources.map(r => r.key.toLowerCase()))
  const classResPalette = ['var(--accent)', 'var(--info)', 'var(--success)', 'var(--warning)']
  const extraClassRes: DossierResource[] = asArr<JsonObj>(sheet.class_resources)
    .filter((row) => {
      const id = String(row.id || row.name || '').toLowerCase()
      const max = asNum(row.maximum ?? row.max) ?? 0
      return Boolean(id) && max > 0 && !seenRes.has(id)
    })
    .map((row, idx) => ({
      key: String(row.id || row.name || idx),
      label: String(row.name || row.id || ''),
      current: asNum(row.current) ?? 0,
      max: asNum(row.maximum ?? row.max) ?? 0,
      colorVar: classResPalette[(baseResources.length + idx) % classResPalette.length]!,
      wide: false,
    }))
  const resources = [...baseResources, ...extraClassRes]

  const conditions = asArr(sheet.conditions).map(c => String(c)).filter(Boolean)

  const permanentModifiers = asArr<JsonObj>(sheet.permanent_modifiers).map((mod, idx) => {
    const effects = asArr<JsonObj>(mod.effects).map((eff) => {
      const bonus = asNum(eff.bonus) ?? 0
      const abilityName = String(eff.ability_name || eff.ability || '')
      const before = asNum(eff.before)
      const after = asNum(eff.after)
      const range = before !== null && after !== null ? ` (${before}→${after})` : ''
      return `${abilityName} ${fmtSigned(bonus)}${range}`
    })
    return {
      id: String(mod.id || idx),
      name: String(mod.name || mod.source_ref || ''),
      summary: effects.join(' · '),
    }
  }).filter(m => Boolean(m.name))

  // Build metadata
  const classLevels = asArr<JsonObj>(build.class_levels).map((row) => {
    const cls = localizeRefOrSkill(row.class_ref, t)
    const sub = localizeRefOrSkill(row.subclass_ref, t)
    const lvl = asNum(row.level)
    const base = sub ? `${cls} (${sub})` : cls
    return lvl !== null ? `${base} Lv.${lvl}` : base
  }).filter(Boolean)

  const feats = [
    ...asArr<string>(build.origin_feat_refs),
    ...asArr<string>(build.feat_refs),
  ].map(r => localizeRefOrSkill(r, t)).filter(Boolean)

  const buildMeta: FullDossierBuildMeta = {
    species: localizeRefOrSkill(build.species_ref, t) || String(sheet.race || '').trim(),
    background: localizeRefOrSkill(build.background_ref, t) || '',
    classes: classLevels.length ? classLevels : (classText ? [classText] : []),
    feats: [...new Set(feats)],
    size: localizeRefOrSkill(build.size, t),
    alignment: localizeRefOrSkill(build.alignment, t),
    proficiencies: {
      armor: asArr<string>(profs.armor_refs).map(r => localizeRefOrSkill(r, t)).filter(Boolean),
      weapons: asArr<string>(profs.weapon_refs).map(r => localizeRefOrSkill(r, t)).filter(Boolean),
      tools: asArr<string>(profs.tool_refs).map(r => localizeRefOrSkill(r, t)).filter(Boolean),
      languages: asArr<string>(profs.language_refs).map(r => localizeRefOrSkill(r, t)).filter(Boolean),
    },
  }

  const classFeatures: FullDossierClassFeature[] = asArr<JsonObj>(sheet.class_features).map((feat, idx) => {
    const vals = asObj(feat.values)
    const parts: string[] = []
    if (typeof vals.unarmed_damage_die === 'string' && vals.unarmed_damage_die) {
      parts.push(vals.unarmed_damage_die)
    }
    if (Array.isArray(vals.unarmed_ability_choice) && vals.unarmed_ability_choice.length) {
      parts.push(vals.unarmed_ability_choice.map(a => englishAttrKey(String(a), options?.ruleAttrs)).join(' / '))
    }
    return {
      id: String(feat.id || feat.name || idx),
      name: String(feat.name || feat.id || ''),
      summary: String(feat.summary || ''),
      detail: parts.join(' · '),
    }
  }).filter(f => Boolean(f.name))

  const equipment = asArr<CharacterItem>(sheet.equipment)
  const inventory = asArr<CharacterItem>(sheet.inventory)
  const keyItems = asArr<CharacterItem>(sheet.key_items)

  // Spellcasting
  const slotsCurrent = asObj(classMagic.slots_current)
  const slotsMax = asObj(classMagic.slots_max)
  const slotLevels = [...new Set([...Object.keys(slotsCurrent), ...Object.keys(slotsMax)])]
    .filter(lvl => /^\d+$/.test(lvl))
    .sort((a, b) => Number(a) - Number(b))
  const slots: FullDossierSpellSlot[] = slotLevels
    .map(lvl => ({ level: lvl, current: asNum(slotsCurrent[lvl]) ?? 0, max: asNum(slotsMax[lvl]) ?? 0 }))
    .filter(s => s.max > 0)

  const cantrips = asArr<string>(classMagic.cantrip_refs).map(r => localizeRefOrSkill(r, t)).filter(Boolean)
  const preparedSpells = asArr<string>(classMagic.prepared_spell_refs).map(r => localizeRefOrSkill(r, t)).filter(Boolean)
  const featSpells: FullDossierFeatSpell[] = asArr<JsonObj>(spellcastingObj.magic_initiate).map((row) => ({
    feat: localizeRefOrSkill(row.feat_ref, t),
    ability: row.spellcasting_ability ? localizeAttrKey(String(row.spellcasting_ability), t, options?.ruleAttrs, options?.locale) : '',
    cantrips: asArr<string>(row.cantrip_ids).map(r => localizeRefOrSkill(r, t)).filter(Boolean),
    spell: row.level_1_spell_id ? localizeRefOrSkill(row.level_1_spell_id, t) : '',
    freeCastUsed: Boolean(row.free_cast_used),
  }))

  const spellAbilityRaw = String(classMagic.ability || '').trim()
  const atkNum = asNum(classMagic.attack_bonus)
  const dcNum = asNum(classMagic.save_dc)
  const hasSpells = Boolean(
    spellAbilityRaw || slots.length > 0 || cantrips.length > 0 || preparedSpells.length > 0 || featSpells.length > 0,
  )

  const spellcasting: FullDossierSpellcasting = {
    hasSpells,
    abilityLabel: spellAbilityRaw
      ? localizeAttrKey(spellAbilityRaw, t, options?.ruleAttrs, options?.locale)
      : '',
    attackBonus: atkNum !== null ? fmtSigned(atkNum) : '—',
    saveDc: dcNum !== null ? String(dcNum) : '—',
    slots,
    cantrips,
    preparedSpells,
    featSpells,
  }

  const rp = asObj(sheet.roleplay_profile)
  const sheetProfile = asObj(sheet.profile)
  const profile: FullDossierProfile = {
    pronouns: String(canonicalProfile.pronouns || sheetProfile.pronouns || '').trim(),
    appearance: String(canonicalProfile.appearance || sheetProfile.appearance || '').trim(),
    personality: String(canonicalProfile.personality || sheetProfile.personality || '').trim(),
    backstory: String(canonicalProfile.backstory || sheetProfile.backstory || sheet.background || '').trim(),
    ideals: String(canonicalProfile.ideals || sheetProfile.ideals || '').trim(),
    bonds: String(canonicalProfile.bonds || sheetProfile.bonds || '').trim(),
    flaws: String(canonicalProfile.flaws || sheetProfile.flaws || '').trim(),
    notes: String(canonicalProfile.notes || sheetProfile.notes || '').trim(),
    voiceProfile: String(sheet.voice_profile || '').trim(),
    roleplaySpeechStyles: asArr<unknown>(rp.speech_styles)
      .filter((item): item is string => typeof item === 'string')
      .map((item) => item.trim())
      .filter(Boolean)
      .slice(0, 4),
    roleplayCatchphrase: String(rp.catchphrase || '').trim(),
    roleplaySocialTendency: String(rp.social_tendency || '').trim(),
    roleplaySampleLines: String(rp.sample_lines || '').trim(),
  }

  return {
    isAuthoritative,
    level,
    xp,
    subtitleParts,
    hp,
    maxHp,
    tempHp,
    proficiencyBonus,
    facts,
    abilities,
    saves,
    rulesetSkills,
    genericSkills,
    resources,
    conditions,
    permanentModifiers,
    buildMeta,
    classFeatures,
    equipment,
    inventory,
    keyItems,
    spellcasting,
    profile,
  }
}
