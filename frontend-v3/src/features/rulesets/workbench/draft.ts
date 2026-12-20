import type { AppLocale } from '@/i18n'
import type { PlanAffectingField, Requirement } from './types.gen'

export type WorkbenchDraft = Record<string, unknown>
export type ContentLocale = 'zh-CN' | 'en'
export type AbilityKey = (typeof ABILITY_KEYS)[number]
export type PlanInputs = Record<PlanAffectingField, string | null>

export const ABILITY_KEYS = ['str', 'dex', 'con', 'int', 'wis', 'cha'] as const

export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

/** Deep-copy a JSON-safe draft value so mutated copies never share references. */
export function cloneDraftValue<T>(value: T): T {
  if (value === null || typeof value !== 'object') return value
  return JSON.parse(JSON.stringify(value)) as T
}

export function cloneDraft(draft: WorkbenchDraft): WorkbenchDraft {
  return cloneDraftValue(draft)
}

/**
 * Structural starting draft for a fresh creation flow.
 * Mirrors the legacy builder key set (the server reads the same keys) plus the
 * workbench-only blocks. It deliberately does not preset `ability_roll`.
 */
export function emptyDraft(contentLocale: ContentLocale): WorkbenchDraft {
  return {
    locale: contentLocale,
    name: '',
    level: 1,
    alignment: 'neutral',
    ability_method: 'standard_array',
    base_abilities: {},
    background_ability_bonuses: {},
    class_ref: '',
    species_ref: '',
    background_ref: '',
    species_choice_answers: {},
    species_skill_refs: [],
    species_feat_refs: [],
    feat_choice_answers: {},
    class_skill_refs: [],
    class_tool_refs: [],
    equipment_package_ref: '',
    background_equipment_package_ref: '',
    language_refs: ['language:common'],
    class_spell_choices: {},
    ability_roll_history: [],
    persona: {},
    features: {},
    choices: {},
  }
}

function splitDraftPath(path: string): string[] {
  const parts = path.split('.')
  if (!path || parts.some((part) => !part)) {
    throw new Error(`invalid draft path: ${path}`)
  }
  return parts
}

export function getDraftPath(draft: WorkbenchDraft, path: string): unknown {
  const parts = splitDraftPath(path)
  let cursor: unknown = draft
  for (const part of parts) {
    if (!isPlainObject(cursor) || !Object.prototype.hasOwnProperty.call(cursor, part)) {
      return undefined
    }
    cursor = cursor[part]
  }
  return cursor
}

/**
 * Immutable dotted-path write. Missing intermediates (or non-object values on
 * the way) are replaced with a fresh `{}`. `undefined` deletes the leaf key.
 */
export function setDraftPath(draft: WorkbenchDraft, path: string, value: unknown): WorkbenchDraft {
  const parts = splitDraftPath(path)
  const next = cloneDraft(draft)
  let cursor: Record<string, unknown> = next
  for (let index = 0; index < parts.length - 1; index += 1) {
    const part = parts[index]
    const child = cursor[part]
    if (!isPlainObject(child)) {
      const created: Record<string, unknown> = {}
      cursor[part] = created
      cursor = created
    } else {
      cursor = child
    }
  }
  const leaf = parts[parts.length - 1]
  if (value === undefined) delete cursor[leaf]
  else cursor[leaf] = cloneDraftValue(value)
  return next
}

/** Dotted draft path addressed by a requirement (`payload.draft_key` [+ `choice_id`]). */
export function requirementDraftKey(requirement: Requirement): string {
  const payload = requirement.payload ?? {}
  const draftKey = typeof payload.draft_key === 'string' ? payload.draft_key : ''
  if (!draftKey) return ''
  const choiceId = typeof payload.choice_id === 'string' ? payload.choice_id : ''
  return choiceId ? `${draftKey}.${choiceId}` : draftKey
}

export function requirementSelection(requirement: Requirement, draft: WorkbenchDraft): unknown {
  const key = requirementDraftKey(requirement)
  return key ? getDraftPath(draft, key) : undefined
}

function cleanRef(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null
}

/** Normalize the four plan-affecting fields as echoed by `CharacterPlan.inputs`. */
export function normalizePlanInputs(raw: unknown): PlanInputs {
  const record = isPlainObject(raw) ? raw : {}
  return {
    class_ref: cleanRef(record.class_ref),
    species_ref: cleanRef(record.species_ref),
    background_ref: cleanRef(record.background_ref),
    subclass_ref: cleanRef(record.subclass_ref),
  }
}

/** Mirror of the server-side `extract_plan_inputs` (subclass lives under features). */
export function planInputs(draft: WorkbenchDraft): PlanInputs {
  const features = isPlainObject(draft.features) ? draft.features : {}
  return {
    class_ref: cleanRef(draft.class_ref),
    species_ref: cleanRef(draft.species_ref),
    background_ref: cleanRef(draft.background_ref),
    subclass_ref: cleanRef(features.subclass_ref),
  }
}

export function samePlanInputs(a: PlanInputs, b: PlanInputs): boolean {
  return (
    a.class_ref === b.class_ref
    && a.species_ref === b.species_ref
    && a.background_ref === b.background_ref
    && a.subclass_ref === b.subclass_ref
  )
}

/** Rule content only ships in zh-CN / en; every other UI locale falls back to en. */
export function ruleContentLocale(uiLocale: AppLocale): ContentLocale {
  return uiLocale === 'zh-CN' ? 'zh-CN' : 'en'
}
