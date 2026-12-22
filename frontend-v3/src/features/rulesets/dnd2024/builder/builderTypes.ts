import type { AbilityKey } from '@/features/rulesets/workbench'
import { ABILITY_KEYS } from '@/features/rulesets/workbench'

export type BuilderMode = 'quick' | 'guided' | 'expert'
export type BuilderStep = 1 | 2 | 3 | 4

export interface BuilderChoiceOption {
  ref: string
  name: string
  description?: string
  summary?: string
  difficulty?: string
  source_ref?: string
  facts?: Record<string, unknown>
}

export interface BuilderSpeciesChoice {
  id: string
  name?: string
  count?: number
  option_ids?: string[]
  option_refs?: string[]
}

export interface BuilderFeatChoiceSpec {
  id: string
  name: string
  count: number
  options: Array<{ value: string; name: string; description?: string; available?: boolean }>
}

export interface BuilderFeatChoiceEntry {
  feat_ref: string
  name: string
  specs: BuilderFeatChoiceSpec[]
}

export interface BuilderInvocationOption {
  value: string
  name: string
  description?: string
  available?: boolean
  bind_options?: Array<{ value: string; name: string; available?: boolean }>
}

export interface BuilderInvocationSlot {
  id: string
  owner: string
  feature_id: string
  choice_id: string
  name?: string
  count: number
  options: BuilderInvocationOption[]
}

export interface BuilderSpellOption {
  ref: string
  id?: string
  name: string
  level: number
  school?: string
  ritual?: boolean
  concentration?: boolean
  casting_time?: string
  range?: string
  duration?: string
  components?: string[]
  description?: string
}

export interface BuilderClassSpells {
  cantrips: BuilderSpellOption[]
  leveled_spells: BuilderSpellOption[]
  requirements: {
    cantrip_count: number
    spellbook_minimum: number
    prepared_spell_count: number
  }
}

export interface BuilderQuickPreset {
  id: string
  name: string
  summary?: string
  difficulty?: string
  draft: Record<string, unknown>
}

export interface BuilderChoicesCatalog {
  classes: BuilderChoiceOption[]
  species: BuilderChoiceOption[]
  backgrounds: BuilderChoiceOption[]
  quick_presets: BuilderQuickPreset[]
  recommended_base_abilities: Record<string, number>
  background_ability_refs: string[]
  background_bonus_ability_refs: string[]
  class_skills: BuilderChoiceOption[]
  class_skill_count: number
  species_sizes: string[]
  species_choices: BuilderSpeciesChoice[]
  species_skills: BuilderChoiceOption[]
  species_skill_count: number
  species_feats: BuilderChoiceOption[]
  species_feat_count: number
  origin_feats: BuilderChoiceOption[]
  default_background_feat_ref: string
  class_tools: BuilderChoiceOption[]
  class_tool_count: number
  feat_choices: BuilderFeatChoiceEntry[]
  invocation_choices: BuilderInvocationSlot[]
  class_spells: BuilderClassSpells | null
  recommended_class_spells: {
    cantrip_ids?: string[]
    prepared_spell_ids?: string[]
    spellbook_ids?: string[]
  }
  equipment_packages: BuilderChoiceOption[]
  background_equipment_packages: BuilderChoiceOption[]
  languages: BuilderChoiceOption[]
}

export const STANDARD_ARRAY_VALUES = [15, 14, 13, 12, 10, 8] as const

export const DEFAULT_POINT_BUY_COSTS: Record<number, number> = {
  8: 0, 9: 1, 10: 2, 11: 3, 12: 4, 13: 5, 14: 7, 15: 9,
}

export function emptyBuilderChoices(): BuilderChoicesCatalog {
  return {
    classes: [],
    species: [],
    backgrounds: [],
    quick_presets: [],
    recommended_base_abilities: {},
    background_ability_refs: [],
    background_bonus_ability_refs: [],
    class_skills: [],
    class_skill_count: 0,
    species_sizes: [],
    species_choices: [],
    species_skills: [],
    species_skill_count: 0,
    species_feats: [],
    species_feat_count: 0,
    origin_feats: [],
    default_background_feat_ref: '',
    class_tools: [],
    class_tool_count: 0,
    feat_choices: [],
    invocation_choices: [],
    class_spells: null,
    recommended_class_spells: {},
    equipment_packages: [],
    background_equipment_packages: [],
    languages: [],
  }
}

export function parseBuilderChoicesResponse(raw: Record<string, unknown> | null | undefined): BuilderChoicesCatalog {
  const base = emptyBuilderChoices()
  if (!raw || typeof raw !== 'object') return base
  const src = (raw.choices && typeof raw.choices === 'object' ? raw.choices : raw) as Record<string, unknown>
  const arr = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : [])
  const obj = <T extends Record<string, unknown>>(v: unknown): T =>
    (v && typeof v === 'object' && !Array.isArray(v) ? (v as T) : ({} as T))
  const num = (v: unknown): number => {
    const n = Number(v)
    return Number.isFinite(n) ? n : 0
  }

  const rawSpells = src.class_spells && typeof src.class_spells === 'object'
    ? (src.class_spells as Record<string, unknown>)
    : null
  const classSpells: BuilderClassSpells | null = rawSpells && 'requirements' in rawSpells
    ? {
        cantrips: arr<BuilderSpellOption>(rawSpells.cantrips),
        leveled_spells: arr<BuilderSpellOption>(rawSpells.leveled_spells),
        requirements: {
          cantrip_count: num((rawSpells.requirements as Record<string, unknown> | undefined)?.cantrip_count),
          spellbook_minimum: num((rawSpells.requirements as Record<string, unknown> | undefined)?.spellbook_minimum),
          prepared_spell_count: num((rawSpells.requirements as Record<string, unknown> | undefined)?.prepared_spell_count),
        },
      }
    : null

  return {
    classes: arr<BuilderChoiceOption>(src.classes),
    species: arr<BuilderChoiceOption>(src.species),
    backgrounds: arr<BuilderChoiceOption>(src.backgrounds),
    quick_presets: arr<BuilderQuickPreset>(src.quick_presets),
    recommended_base_abilities: obj<Record<string, number>>(src.recommended_base_abilities),
    background_ability_refs: arr<string>(src.background_ability_refs),
    background_bonus_ability_refs: arr<string>(src.background_bonus_ability_refs),
    class_skills: arr<BuilderChoiceOption>(src.class_skills),
    class_skill_count: num(src.class_skill_count),
    species_sizes: arr<string>(src.species_sizes),
    species_choices: arr<BuilderSpeciesChoice>(src.species_choices),
    species_skills: arr<BuilderChoiceOption>(src.species_skills),
    species_skill_count: num(src.species_skill_count),
    species_feats: arr<BuilderChoiceOption>(src.species_feats),
    species_feat_count: num(src.species_feat_count),
    origin_feats: arr<BuilderChoiceOption>(src.origin_feats),
    default_background_feat_ref: typeof src.default_background_feat_ref === 'string' ? src.default_background_feat_ref : '',
    class_tools: arr<BuilderChoiceOption>(src.class_tools),
    class_tool_count: num(src.class_tool_count),
    feat_choices: arr<BuilderFeatChoiceEntry>(src.feat_choices),
    invocation_choices: arr<BuilderInvocationSlot>(src.invocation_choices),
    class_spells: classSpells,
    recommended_class_spells: obj<BuilderChoicesCatalog['recommended_class_spells']>(src.recommended_class_spells),
    equipment_packages: arr<BuilderChoiceOption>(src.equipment_packages),
    background_equipment_packages: arr<BuilderChoiceOption>(src.background_equipment_packages),
    languages: arr<BuilderChoiceOption>(src.languages),
  }
}

export function computePointBuySpent(
  baseAbilities: Record<string, unknown>,
  costs: Record<number, number> = DEFAULT_POINT_BUY_COSTS,
): number {
  return ABILITY_KEYS.reduce((total, key) => {
    const score = Number(baseAbilities[key] ?? 8)
    const cost = costs[score]
    return total + (typeof cost === 'number' ? cost : 99)
  }, 0)
}

export function swapAbilityValue(
  current: Record<string, unknown>,
  targetKey: AbilityKey,
  nextValue: number,
  pool: readonly number[],
): Record<AbilityKey, number> {
  const result = {} as Record<AbilityKey, number>
  for (let i = 0; i < ABILITY_KEYS.length; i += 1) {
    const k = ABILITY_KEYS[i]!
    const existing = Number(current[k])
    result[k] = Number.isFinite(existing) ? existing : (pool[i] ?? 10)
  }
  const prevValue = result[targetKey]
  if (prevValue === nextValue) return result
  const holder = ABILITY_KEYS.find(k => k !== targetKey && result[k] === nextValue)
  result[targetKey] = nextValue
  if (holder) result[holder] = prevValue
  return result
}

export function stepForIssueField(field?: string | null, requirementId?: string | null): BuilderStep {
  const key = String(field || requirementId || '').toLowerCase()
  if (!key) return 4
  if (key.includes('name') || key.includes('class_ref') || key.includes('species_ref') || key.includes('background_ref') || key.includes('alignment')) {
    return 1
  }
  if (key.includes('abilit') || key.includes('background_ability') || key.includes('roll')) {
    return 2
  }
  if (
    key.includes('skill') || key.includes('spell') || key.includes('cantrip') || key.includes('equipment')
    || key.includes('tool') || key.includes('feat') || key.includes('species_') || key.includes('language')
    || key.includes('invocation') || key.includes('feature_choice') || key.includes('known_form')
  ) {
    return 3
  }
  return 4
}

export function backgroundFeatFieldPatch(
  draft: Record<string, unknown>,
  catalog: BuilderChoicesCatalog,
  ref: string | undefined,
): Record<string, unknown> {
  const oldRef = String(draft.background_feat_ref || '') || catalog.default_background_feat_ref || ''
  const nextRef = ref || catalog.default_background_feat_ref || ''
  const patch: Record<string, unknown> = { background_feat_ref: ref }
  const root = (draft.feat_choice_answers && typeof draft.feat_choice_answers === 'object'
    ? draft.feat_choice_answers
    : {}) as Record<string, unknown>
  if (oldRef && oldRef !== nextRef && oldRef in root) {
    const next = { ...root }
    delete next[oldRef]
    patch.feat_choice_answers = next
  }
  return patch
}
