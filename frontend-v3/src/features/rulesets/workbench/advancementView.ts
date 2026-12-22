import { ABILITY_KEYS, isPlainObject, type AbilityKey, type WorkbenchDraft } from './draft'
import { featureStatus } from './advancementFeatures'
import { spellStatus } from './advancementSpells'
import type { RequirementState } from './requirementView'
import type { Issue, Requirement } from './types.gen'

export type AdvancementRequirementKind =
  | 'single'
  | 'asi'
  | 'spell'
  | 'feature'
  | 'metamagic'
  | 'metamagic_replace'
  | 'known_forms'
  | 'hp'
  | 'unsupported'

export interface AbilityIncreaseProfile {
  points: number
  allowed: 'any' | AbilityKey[]
  maximum: number | null
  pattern: string
  auto: { ability: AbilityKey; points: number } | null
}

export interface AbilityProfileResolution {
  status: 'profile' | 'none' | 'unknown'
  profile: AbilityIncreaseProfile | null
}

export interface AdvancementRequirementStatus {
  state: RequirementState
  issues: Issue[]
}

export interface HpState {
  method: 'fixed' | 'rolled'
  roll: number | null
  complete: boolean
  hitDie: number
  minRoll: number
  fixedHp: number | null
}

export interface MetamagicReplaceState {
  drop: string
  add: string
}

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function isAbilityKey(value: unknown): value is AbilityKey {
  return typeof value === 'string' && (ABILITY_KEYS as readonly string[]).includes(value)
}

export function advancementDraftKey(requirement: Requirement): string {
  return textOf(requirement.payload?.draft_key)
}

/** Choice-block key (`choices.feat_ref` -> `feat_ref`). */
export function choiceKeyOf(requirement: Requirement): string {
  const key = advancementDraftKey(requirement)
  return key.startsWith('choices.') ? key.slice('choices.'.length) : key
}

export function readChoices(draft: WorkbenchDraft): Record<string, unknown> {
  return isPlainObject(draft.choices) ? draft.choices : {}
}

/** Classify an advancement requirement by its kind + payload; anything else is read-only. */
export function requirementKindOf(requirement: Requirement): AdvancementRequirementKind {
  const key = advancementDraftKey(requirement)
  const payload = requirement.payload ?? {}
  switch (requirement.kind) {
    case 'subclass':
      return key === 'choices.subclass_ref' ? 'single' : 'unsupported'
    case 'feat':
      return key === 'choices.feat_ref' || key === 'choices.epic_boon_ref' ? 'single' : 'unsupported'
    case 'asi':
      return key === 'choices.ability_score_increases' ? 'asi' : 'unsupported'
    case 'spell':
      return key === 'choices.class_spell_choices' ? 'spell' : 'unsupported'
    case 'feature_option': {
      const slot = payload.slot
      const validSlot = isPlainObject(slot)
        && typeof slot.owner === 'string' && slot.owner.length > 0
        && typeof slot.feature_id === 'string' && slot.feature_id.length > 0
        && typeof slot.choice_id === 'string' && slot.choice_id.length > 0
      return key === 'choices.feature_choices' && validSlot ? 'feature' : 'unsupported'
    }
    case 'choice':
      if (key === 'choices.hp_method') return 'hp'
      if (key === 'choices.metamagic_replace') return 'metamagic_replace'
      if (key === 'choices.metamagic_option_ids') return 'metamagic'
      if (key === 'choices.known_form_refs') return 'known_forms'
      return 'unsupported'
    default:
      return 'unsupported'
  }
}

export function isSupportedRequirement(requirement: Requirement): boolean {
  return requirementKindOf(requirement) !== 'unsupported'
}

export function singleValue(requirement: Requirement, draft: WorkbenchDraft): string {
  const key = choiceKeyOf(requirement)
  return key ? textOf(readChoices(draft)[key]) : ''
}

export function selectSingleChoices(
  requirement: Requirement,
  draft: WorkbenchDraft,
  ref: string,
): Record<string, unknown> {
  const key = choiceKeyOf(requirement)
  const choices = { ...readChoices(draft) }
  if (!key) return choices
  choices[key] = ref
  return choices
}

function normalizeAllowed(value: unknown): 'any' | AbilityKey[] | null {
  if (value === 'any') return 'any'
  if (!Array.isArray(value)) return null
  const keys = value.filter(isAbilityKey)
  return keys.length > 0 ? keys : null
}

function normalizeAuto(value: unknown): { ok: boolean; auto: { ability: AbilityKey; points: number } | null } {
  if (value === null || value === undefined) return { ok: true, auto: null }
  if (!isPlainObject(value)) return { ok: false, auto: null }
  if (!isAbilityKey(value.ability) || !isInteger(value.points) || value.points <= 0) {
    return { ok: false, auto: null }
  }
  return { ok: true, auto: { ability: value.ability, points: value.points } }
}

function normalizeProfile(raw: unknown): AbilityIncreaseProfile | null {
  if (!isPlainObject(raw)) return null
  if (!isInteger(raw.points) || raw.points < 0) return null
  const allowed = normalizeAllowed(raw.allowed)
  if (!allowed) return null
  const pattern = textOf(raw.pattern)
  if (!pattern) return null
  const maximum = isInteger(raw.maximum) ? raw.maximum : null
  const auto = normalizeAuto(raw.auto)
  if (!auto.ok) return null
  return { points: raw.points, allowed, maximum, pattern, auto: auto.auto }
}

/**
 * Resolve the ASI profile in force: a selected feat option's own
 * `facts.ability_increase` wins (explicit `null` means "no increase"), a slot
 * without that fact falls back to the slot-level payload.
 */
export function resolveAbilityProfile(
  requirements: readonly Requirement[] | null | undefined,
  draft: WorkbenchDraft,
): AbilityProfileResolution {
  const list: readonly Requirement[] = Array.isArray(requirements) ? requirements : []
  const choices = readChoices(draft)
  const asi = list.find((requirement) => requirementKindOf(requirement) === 'asi') ?? null
  for (const key of ['feat_ref', 'epic_boon_ref']) {
    const selected = textOf(choices[key])
    if (!selected) continue
    const owner = list.find(
      (requirement) => requirementKindOf(requirement) === 'single' && choiceKeyOf(requirement) === key,
    )
    const option = owner?.options?.find((row) => row.ref === selected)
    const facts = option?.facts
    if (!facts || !Object.prototype.hasOwnProperty.call(facts, 'ability_increase')) continue
    const raw = facts.ability_increase
    if (raw === null) return { status: 'none', profile: null }
    const profile = normalizeProfile(raw)
    return profile ? { status: 'profile', profile } : { status: 'unknown', profile: null }
  }
  if (!asi) return { status: 'none', profile: null }
  const payload = asi.payload ?? {}
  const profile = normalizeProfile({
    points: payload.total,
    allowed: payload.allowed,
    maximum: payload.maximum_score,
    pattern: payload.pattern,
    auto: payload.auto,
  })
  return profile ? { status: 'profile', profile } : { status: 'unknown', profile: null }
}

export function abilityIncreaseProfile(
  requirements: readonly Requirement[] | null | undefined,
  draft: WorkbenchDraft,
): AbilityIncreaseProfile | null {
  return resolveAbilityProfile(requirements, draft).profile
}

function rawIncrements(draft: WorkbenchDraft): Record<string, unknown> {
  const raw = readChoices(draft).ability_score_increases
  return isPlainObject(raw) ? raw : {}
}

/** Positive integer increments keyed by ability (invalid entries dropped). */
export function abilityIncrements(draft: WorkbenchDraft): Record<AbilityKey, number> {
  const raw = rawIncrements(draft)
  const out = {} as Record<AbilityKey, number>
  for (const key of ABILITY_KEYS) {
    const value = raw[key]
    if (isInteger(value) && value > 0) out[key] = value
  }
  return out
}

export function allowedIncrementValues(profile: AbilityIncreaseProfile): number[] {
  return profile.pattern === '2_or_1_1' ? [0, 1, 2] : [0, 1]
}

export function autoIncrements(profile: AbilityIncreaseProfile): Record<AbilityKey, number> | null {
  if (!profile.auto) return null
  return { [profile.auto.ability]: profile.auto.points } as Record<AbilityKey, number>
}

/**
 * Apply one increment choice; returns the next positive-only increment map or
 * `null` when the key/value is illegal or the total would exceed `points`.
 */
export function setAbilityIncrement(
  profile: AbilityIncreaseProfile,
  increments: Record<string, number>,
  key: string,
  value: number,
): Record<AbilityKey, number> | null {
  if (profile.auto) return null
  if (!isAbilityKey(key)) return null
  if (profile.allowed !== 'any' && !profile.allowed.includes(key)) return null
  if (!isInteger(value) || !allowedIncrementValues(profile).includes(value)) return null
  const next = {} as Record<AbilityKey, number>
  for (const [entryKey, entryValue] of Object.entries(increments)) {
    if (isAbilityKey(entryKey) && isInteger(entryValue) && entryValue > 0) {
      next[entryKey] = entryValue
    }
  }
  if (value === 0) delete next[key]
  else next[key as AbilityKey] = value
  const total = Object.values(next).reduce((sum, entry) => sum + entry, 0)
  if (total > profile.points) return null
  return next
}

export function abilityIncreaseComplete(
  profile: AbilityIncreaseProfile,
  increments: Record<string, unknown>,
): boolean {
  if (profile.auto) {
    const auto = autoIncrements(profile)!
    const entries = Object.entries(increments).filter(([, value]) => value !== undefined && value !== null)
    if (entries.length !== Object.keys(auto).length) return false
    return entries.every(([key, value]) => (auto as Record<string, unknown>)[key] === value)
  }
  const values = allowedIncrementValues(profile)
  let total = 0
  let nonzero = 0
  for (const [key, value] of Object.entries(increments)) {
    if (value === undefined || value === null) continue
    if (!isAbilityKey(key)) return false
    if (profile.allowed !== 'any' && !profile.allowed.includes(key)) return false
    if (!isInteger(value) || !values.includes(value)) return false
    if (value === 0) continue
    total += value
    nonzero += 1
  }
  if (total !== profile.points) return false
  if (profile.pattern === '2_or_1_1') return nonzero === 1 || nonzero === 2
  return nonzero === 1
}

/**
 * Pick a feat/boon ref and reconcile `choices.ability_score_increases` with
 * the newly selected option's profile (clear for no-grant, auto-fill for auto,
 * keep a still-legal allocation, otherwise clear).
 */
export function selectFeatChoices(
  requirement: Requirement,
  asiRequirement: Requirement | null,
  draft: WorkbenchDraft,
  ref: string,
): Record<string, unknown> {
  const next = selectSingleChoices(requirement, draft, ref)
  const requirements = asiRequirement ? [requirement, asiRequirement] : [requirement]
  const resolved = resolveAbilityProfile(requirements, { ...draft, choices: next })
  if (resolved.status === 'profile' && resolved.profile && !resolved.profile.auto) {
    const existing = rawIncrements({ ...draft, choices: next })
    if (!abilityIncreaseComplete(resolved.profile, existing)) {
      delete next.ability_score_increases
    }
    return next
  }
  if (resolved.status === 'profile' && resolved.profile) {
    next.ability_score_increases = autoIncrements(resolved.profile)
    return next
  }
  delete next.ability_score_increases
  return next
}

export function setChoiceList(
  draft: WorkbenchDraft,
  key: string,
  refs: readonly string[],
): Record<string, unknown> {
  const choices = { ...readChoices(draft) }
  if (refs.length > 0) choices[key] = [...refs]
  else delete choices[key]
  return choices
}

function refList(draft: WorkbenchDraft, key: string): string[] {
  const raw = readChoices(draft)[key]
  if (!Array.isArray(raw)) return []
  return raw.filter((item): item is string => typeof item === 'string' && item.length > 0)
}

export function toggleKnownForm(
  requirement: Requirement,
  draft: WorkbenchDraft,
  ref: string,
): Record<string, unknown> | null {
  const key = choiceKeyOf(requirement) || 'known_form_refs'
  const list = refList(draft, key)
  if (list.includes(ref)) {
    return setChoiceList(draft, key, list.filter((item) => item !== ref))
  }
  const payload = requirement.payload ?? {}
  const limit = isInteger(payload.count) ? payload.count : (requirement.min_selections ?? 1)
  if (limit >= 0 && list.length >= limit) return null
  return setChoiceList(draft, key, [...list, ref])
}

export function metamagicReplaceState(draft: WorkbenchDraft): MetamagicReplaceState {
  const raw = readChoices(draft).metamagic_replace
  if (!isPlainObject(raw)) return { drop: '', add: '' }
  return { drop: textOf(raw.drop), add: textOf(raw.add) }
}

/** Store the swap only when both sides are chosen; any partial pair clears the key. */
export function setMetamagicReplace(
  draft: WorkbenchDraft,
  drop: string,
  add: string,
): Record<string, unknown> {
  const choices = { ...readChoices(draft) }
  const dropValue = textOf(drop)
  const addValue = textOf(add)
  if (dropValue && addValue) choices.metamagic_replace = { drop: dropValue, add: addValue }
  else delete choices.metamagic_replace
  return choices
}

export function hpState(requirement: Requirement, draft: WorkbenchDraft): HpState {
  const payload = requirement.payload ?? {}
  const hitDie = isInteger(payload.hit_die) ? payload.hit_die : 0
  const minRoll = isInteger(payload.min_roll) ? payload.min_roll : 1
  const fixedHp = isInteger(payload.fixed_hp_per_level) ? payload.fixed_hp_per_level : null
  const defaultRef = textOf(payload.default_ref)
  const choices = readChoices(draft)
  const rawMethod = textOf(choices.hp_method)
  const method: 'fixed' | 'rolled' = (rawMethod || defaultRef) === 'rolled' ? 'rolled' : 'fixed'
  const rawRoll = choices.hp_roll
  const roll = isInteger(rawRoll) ? rawRoll : null
  const rollValid = roll !== null && hitDie > 0 && roll >= minRoll && roll <= hitDie
  const hasRoll = rawRoll !== undefined && rawRoll !== null
  return {
    method,
    roll,
    complete: method === 'fixed' ? !hasRoll : rollValid,
    hitDie,
    minRoll,
    fixedHp,
  }
}

export function setHpMethod(
  requirement: Requirement,
  draft: WorkbenchDraft,
  method: 'fixed' | 'rolled',
): Record<string, unknown> {
  const state = hpState(requirement, draft)
  const choices = { ...readChoices(draft) }
  choices.hp_method = method
  if (method === 'fixed') {
    delete choices.hp_roll
  } else if (!(state.roll !== null && state.roll >= state.minRoll && state.roll <= state.hitDie)) {
    delete choices.hp_roll
  }
  return choices
}

/** Write a valid rolled HP value, clear with `null`, or return `null` for invalid input. */
export function setHpRoll(
  requirement: Requirement,
  draft: WorkbenchDraft,
  value: number | null,
): Record<string, unknown> | null {
  const state = hpState(requirement, draft)
  const choices = { ...readChoices(draft) }
  if (value === null) {
    delete choices.hp_roll
    return choices
  }
  if (!isInteger(value) || state.hitDie <= 0 || value < state.minRoll || value > state.hitDie) {
    return null
  }
  choices.hp_roll = value
  return choices
}

function requiredCount(requirement: Requirement): number {
  const count = requirement.payload?.count
  if (isInteger(count)) return count
  return requirement.min_selections ?? 1
}

export function advancementRequirementStatus(
  requirement: Requirement,
  planRequirements: readonly Requirement[] | null | undefined,
  draft: WorkbenchDraft,
  issues: readonly Issue[] = [],
): AdvancementRequirementStatus {
  const own = (issues ?? []).filter((issue) => issue && issue.requirement_id === requirement.id)
  const severities = own.map((issue) => issue.severity ?? 'error')
  if (severities.includes('error')) return { state: 'error', issues: own }
  if (severities.includes('warning')) return { state: 'warning', issues: own }

  let complete = false
  switch (requirementKindOf(requirement)) {
    case 'single':
      complete = singleValue(requirement, draft).length > 0
      break
    case 'asi': {
      const resolved = resolveAbilityProfile(planRequirements, draft)
      if (resolved.status === 'none') complete = true
      else if (resolved.status === 'profile' && resolved.profile) {
        complete = abilityIncreaseComplete(resolved.profile, rawIncrements(draft))
      }
      break
    }
    case 'spell':
      complete = spellStatus(requirement, draft) === 'complete'
      break
    case 'feature':
      complete = featureStatus(requirement, draft) === 'complete'
      break
    case 'metamagic':
      complete = refList(draft, choiceKeyOf(requirement) || 'metamagic_option_ids').length === requiredCount(requirement)
      break
    case 'metamagic_replace': {
      const state = metamagicReplaceState(draft)
      complete = Boolean(state.drop) === Boolean(state.add)
      break
    }
    case 'known_forms':
      complete = refList(draft, choiceKeyOf(requirement) || 'known_form_refs').length === requiredCount(requirement)
      break
    case 'hp':
      complete = hpState(requirement, draft).complete
      break
    default:
      complete = false
  }
  return { state: complete ? 'complete' : 'incomplete', issues: own }
}
