import { isPlainObject, type WorkbenchDraft } from './draft'
import type { PlanOption, Requirement } from './types.gen'

export type SpellGroup = 'cantrip' | 'prepared' | 'spellbook'
export type SpellStatus = 'complete' | 'incomplete'

export interface SpellBaseline {
  cantrip_refs: string[]
  prepared_spell_refs: string[]
  spellbook_refs: string[]
}

export interface SpellSelection extends SpellBaseline {
  free_cast: Record<string, { spell: string }>
  spell_grants: Record<string, unknown>
}

export interface SpellLimits {
  cantrips: number
  prepared: number
  spellbook: number | null
  cantripReplaceLimit: number
  replaceLimit: number
  spellbookAdditions: number
  maximumSpellLevel: number | null
  slotProfile: string
}

export interface FreeCastRow {
  slot_id: string
  feature_id: string
  spell_level: number
  spell_ref: string
  options: PlanOption[]
}

export interface GrantRow {
  slot_id: string
  feature_id: string
  count: number
}

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

function intOr(value: unknown, fallback: number): number {
  return isInteger(value) ? value : fallback
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string' && item.length > 0)
}

function readChoices(draft: WorkbenchDraft): Record<string, unknown> {
  return isPlainObject(draft.choices) ? draft.choices : {}
}

function readSpellBlock(draft: WorkbenchDraft): Record<string, unknown> {
  const raw = readChoices(draft).class_spell_choices
  return isPlainObject(raw) ? raw : {}
}

export function spellBaseline(payload: Record<string, unknown>): SpellBaseline {
  const previous = isPlainObject(payload.previous_lists) ? payload.previous_lists : {}
  return {
    cantrip_refs: stringList(previous.cantrip_refs),
    prepared_spell_refs: stringList(previous.prepared_spell_refs),
    spellbook_refs: stringList(previous.spellbook_refs),
  }
}

export function spellLimits(payload: Record<string, unknown>): SpellLimits {
  const baseline = spellBaseline(payload)
  const slotProfile = textOf(payload.slot_profile)
  const spellbookAdditions = intOr(payload.spellbook_additions, 0)
  const minimum = intOr(payload.spellbook_minimum, 0)
  return {
    cantrips: intOr(payload.cantrip_count, 0),
    prepared: intOr(payload.prepared_spell_count, 0),
    spellbook: slotProfile === 'spellbook'
      ? Math.max(minimum, baseline.spellbook_refs.length + spellbookAdditions)
      : null,
    cantripReplaceLimit: intOr(payload.cantrip_replace_limit, 0),
    replaceLimit: intOr(payload.replace_limit, 0),
    spellbookAdditions,
    maximumSpellLevel: isInteger(payload.maximum_spell_level) ? payload.maximum_spell_level : null,
    slotProfile,
  }
}

function readFreeCast(raw: unknown): Record<string, { spell: string }> {
  const out: Record<string, { spell: string }> = {}
  if (!isPlainObject(raw)) return out
  for (const [slotId, value] of Object.entries(raw)) {
    if (!slotId) continue
    if (typeof value === 'string' && value.length > 0) {
      out[slotId] = { spell: value }
      continue
    }
    if (isPlainObject(value)) {
      const spell = textOf(value.spell)
      if (spell) out[slotId] = { spell }
    }
  }
  return out
}

/** Draft spell lists merged over the `previous_lists` baseline (missing keys fall back). */
export function spellSelection(requirement: Requirement, draft: WorkbenchDraft): SpellSelection {
  const baseline = spellBaseline(requirement.payload ?? {})
  const raw = readSpellBlock(draft)
  const pick = (key: keyof SpellBaseline): string[] => (
    Array.isArray(raw[key]) ? stringList(raw[key]) : [...baseline[key]]
  )
  return {
    cantrip_refs: pick('cantrip_refs'),
    prepared_spell_refs: pick('prepared_spell_refs'),
    spellbook_refs: pick('spellbook_refs'),
    free_cast: readFreeCast(raw.free_cast),
    spell_grants: isPlainObject(raw.spell_grants) ? { ...raw.spell_grants } : {},
  }
}

function materializeChoices(
  draft: WorkbenchDraft,
  selection: SpellSelection,
): Record<string, unknown> {
  const choices = { ...readChoices(draft) }
  const raw = readSpellBlock(draft)
  const block: Record<string, unknown> = {
    ...raw,
    cantrip_refs: [...selection.cantrip_refs],
    prepared_spell_refs: [...selection.prepared_spell_refs],
    spellbook_refs: [...selection.spellbook_refs],
  }
  if (Object.keys(selection.free_cast).length > 0) block.free_cast = { ...selection.free_cast }
  else delete block.free_cast
  if (Object.keys(selection.spell_grants).length > 0) block.spell_grants = { ...selection.spell_grants }
  else delete block.spell_grants
  choices.class_spell_choices = block
  return choices
}

/**
 * Toggle one spell in a group. Returns the next `choices` object, or `null`
 * when the class policy forbids the change (limits, baseline removals, or a
 * prepared spell outside the spellbook).
 */
export function toggleSpell(
  requirement: Requirement,
  draft: WorkbenchDraft,
  group: SpellGroup,
  ref: string,
): Record<string, unknown> | null {
  const payload = requirement.payload ?? {}
  const limits = spellLimits(payload)
  const baseline = spellBaseline(payload)
  const selection = spellSelection(requirement, draft)
  const next: SpellSelection = {
    cantrip_refs: [...selection.cantrip_refs],
    prepared_spell_refs: [...selection.prepared_spell_refs],
    spellbook_refs: [...selection.spellbook_refs],
    free_cast: { ...selection.free_cast },
    spell_grants: { ...selection.spell_grants },
  }
  if (group === 'cantrip') {
    if (next.cantrip_refs.includes(ref)) {
      next.cantrip_refs = next.cantrip_refs.filter((item) => item !== ref)
      const removed = baseline.cantrip_refs.filter((item) => !next.cantrip_refs.includes(item)).length
      if (removed > limits.cantripReplaceLimit) return null
    } else {
      if (next.cantrip_refs.length >= limits.cantrips) return null
      next.cantrip_refs = [...next.cantrip_refs, ref]
    }
  } else if (group === 'prepared') {
    if (next.prepared_spell_refs.includes(ref)) {
      next.prepared_spell_refs = next.prepared_spell_refs.filter((item) => item !== ref)
      const removed = baseline.prepared_spell_refs.filter(
        (item) => !next.prepared_spell_refs.includes(item),
      ).length
      if (removed > limits.replaceLimit) return null
    } else {
      if (next.prepared_spell_refs.length >= limits.prepared) return null
      if (limits.slotProfile === 'spellbook' && !next.spellbook_refs.includes(ref)) return null
      next.prepared_spell_refs = [...next.prepared_spell_refs, ref]
    }
  } else {
    if (next.spellbook_refs.includes(ref)) {
      if (baseline.spellbook_refs.includes(ref)) return null
      next.spellbook_refs = next.spellbook_refs.filter((item) => item !== ref)
      next.prepared_spell_refs = next.prepared_spell_refs.filter((item) => item !== ref)
    } else {
      if (limits.spellbook === null || next.spellbook_refs.length >= limits.spellbook) return null
      next.spellbook_refs = [...next.spellbook_refs, ref]
    }
  }
  return materializeChoices(draft, next)
}

function editableSlots(requirement: Requirement): Array<Record<string, unknown>> {
  const raw = requirement.payload?.free_cast_slots
  if (!Array.isArray(raw)) return []
  return raw.filter((row) => isPlainObject(row) && row.source !== 'fixed')
}

/** Choose (or clear, with `ref === null`) one free-cast slot spell. */
export function setFreeCast(
  requirement: Requirement,
  draft: WorkbenchDraft,
  slotId: string,
  ref: string | null,
): Record<string, unknown> | null {
  const slot = editableSlots(requirement).find((row) => textOf(row.slot_id) === slotId)
  if (!slot) return null
  const selection = spellSelection(requirement, draft)
  const freeCast = { ...selection.free_cast }
  const spell = textOf(ref)
  if (spell) freeCast[slotId] = { spell }
  else delete freeCast[slotId]
  return materializeChoices(draft, { ...selection, free_cast: freeCast })
}

function optionsFromRaw(raw: unknown): PlanOption[] {
  if (!Array.isArray(raw)) return []
  const options: PlanOption[] = []
  for (const row of raw) {
    if (!isPlainObject(row)) continue
    const ref = textOf(row.ref)
    if (!ref) continue
    options.push({
      ref,
      name: textOf(row.name) || ref,
      description: textOf(row.description) || null,
      facts: { level: intOr(row.level, 0) },
    })
  }
  return options
}

export function freeCastRows(requirement: Requirement): FreeCastRow[] {
  const rows: FreeCastRow[] = []
  for (const slot of editableSlots(requirement)) {
    const slotId = textOf(slot.slot_id)
    if (!slotId) continue
    rows.push({
      slot_id: slotId,
      feature_id: textOf(slot.feature_id),
      spell_level: intOr(slot.spell_level, 0),
      spell_ref: textOf(slot.spell_ref),
      options: optionsFromRaw(slot.options),
    })
  }
  return rows
}

export function grantRows(requirement: Requirement): GrantRow[] {
  const raw = requirement.payload?.grant_slots
  if (!Array.isArray(raw)) return []
  const rows: GrantRow[] = []
  for (const row of raw) {
    if (!isPlainObject(row)) continue
    const slotId = textOf(row.slot_id)
    const featureId = textOf(row.feature_id)
    if (!slotId && !featureId) continue
    rows.push({ slot_id: slotId, feature_id: featureId, count: intOr(row.count, 0) })
  }
  return rows
}

export function spellStatus(requirement: Requirement, draft: WorkbenchDraft): SpellStatus {
  const payload = requirement.payload ?? {}
  const choices = readChoices(draft)
  if (requirement.required === false && !isPlainObject(choices.class_spell_choices)) {
    return 'complete'
  }
  const limits = spellLimits(payload)
  const baseline = spellBaseline(payload)
  const selection = spellSelection(requirement, draft)
  if (selection.cantrip_refs.length !== limits.cantrips) return 'incomplete'
  if (selection.prepared_spell_refs.length !== limits.prepared) return 'incomplete'
  if (limits.slotProfile === 'spellbook') {
    if (limits.spellbook === null || selection.spellbook_refs.length !== limits.spellbook) {
      return 'incomplete'
    }
    if (baseline.spellbook_refs.some((ref) => !selection.spellbook_refs.includes(ref))) {
      return 'incomplete'
    }
    if (selection.prepared_spell_refs.some((ref) => !selection.spellbook_refs.includes(ref))) {
      return 'incomplete'
    }
  }
  return 'complete'
}
