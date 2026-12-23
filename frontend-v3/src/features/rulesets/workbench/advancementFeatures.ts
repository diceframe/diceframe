import { isPlainObject, type WorkbenchDraft } from './draft'
import type { Issue, Requirement } from './types.gen'

export interface FeatureSlot {
  owner: string
  feature_id: string
  choice_id: string
}

export interface FeaturePick {
  ref: string
  object_ref: string
}

export type SelectedRefRaw = string | { ref: string; object_ref: string }

export interface FeatureRecord extends FeatureSlot {
  selected_refs: SelectedRefRaw[]
}

export interface FeatureBindOption {
  value: string
  name: string
  available: boolean
  unavailable_reasons: Issue[]
}

export interface FeatureReplaceOption {
  ref: string
  object_ref: string
  name: string
  binding_name: string
}

export interface FeatureReplaceState {
  count: number
  drop_options: FeatureReplaceOption[]
  add_options: FeatureReplaceOption[]
}

export interface FeatureReplaceSelection {
  drop: FeaturePick | null
  add: FeaturePick | null
}

export interface FeatureReplaceInput {
  drop: SelectedRefRaw | null
  add: SelectedRefRaw | null
}

export type FeatureStatus = 'complete' | 'incomplete'

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function readChoices(draft: WorkbenchDraft): Record<string, unknown> {
  return isPlainObject(draft.choices) ? draft.choices : {}
}

function labelFromRef(ref: string): string {
  const tail = ref.includes(':') ? ref.slice(ref.indexOf(':') + 1) : ref
  return tail
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

/** Parse one stored `selected_refs` entry (string ref or `{ref, object_ref}`). */
export function parseFeaturePick(raw: unknown): FeaturePick | null {
  if (typeof raw === 'string' && raw.length > 0) return { ref: raw, object_ref: '' }
  if (isPlainObject(raw)) {
    const ref = textOf(raw.ref)
    if (!ref) return null
    return { ref, object_ref: textOf(raw.object_ref) }
  }
  return null
}

function pickToRaw(pick: FeaturePick): SelectedRefRaw {
  return pick.object_ref ? { ref: pick.ref, object_ref: pick.object_ref } : pick.ref
}

export function featureSlot(requirement: Requirement): FeatureSlot | null {
  const slot = requirement.payload?.slot
  if (!isPlainObject(slot)) return null
  const owner = textOf(slot.owner)
  const featureId = textOf(slot.feature_id)
  const choiceId = textOf(slot.choice_id)
  if (!owner || !featureId || !choiceId) return null
  return { owner, feature_id: featureId, choice_id: choiceId }
}

function sameSlot(a: FeatureSlot, b: FeatureSlot): boolean {
  return a.owner === b.owner && a.feature_id === b.feature_id && a.choice_id === b.choice_id
}

function readRecords(draft: WorkbenchDraft): FeatureRecord[] {
  const raw = readChoices(draft).feature_choices
  if (!Array.isArray(raw)) return []
  const records: FeatureRecord[] = []
  for (const row of raw) {
    if (!isPlainObject(row)) continue
    const owner = textOf(row.owner)
    const featureId = textOf(row.feature_id)
    const choiceId = textOf(row.choice_id)
    if (!owner || !featureId || !choiceId) continue
    const selected: SelectedRefRaw[] = []
    if (Array.isArray(row.selected_refs)) {
      for (const entry of row.selected_refs) {
        const pick = parseFeaturePick(entry)
        if (pick) selected.push(pickToRaw(pick))
      }
    }
    records.push({ owner, feature_id: featureId, choice_id: choiceId, selected_refs: selected })
  }
  return records
}

export function featureRecord(requirement: Requirement, draft: WorkbenchDraft): FeatureRecord | null {
  const slot = featureSlot(requirement)
  if (!slot) return null
  return readRecords(draft).find((record) => sameSlot(record, slot)) ?? null
}

/** Normalized picks of one record (invalid entries dropped). */
export function featurePicks(record: FeatureRecord | null): FeaturePick[] {
  if (!record) return []
  const picks: FeaturePick[] = []
  for (const entry of record.selected_refs) {
    const pick = parseFeaturePick(entry)
    if (pick) picks.push(pick)
  }
  return picks
}

export function featureBindOptions(option: { facts?: Record<string, unknown> }): FeatureBindOption[] {
  const raw = option.facts?.bind_options
  if (!Array.isArray(raw)) return []
  const out: FeatureBindOption[] = []
  for (const row of raw) {
    if (!isPlainObject(row)) continue
    const value = textOf(row.value)
    if (!value) continue
    out.push({
      value,
      name: textOf(row.name) || labelFromRef(value),
      available: row.available !== false,
      unavailable_reasons: Array.isArray(row.unavailable_reasons)
        ? (row.unavailable_reasons as Issue[])
        : [],
    })
  }
  return out
}

function requiredCount(requirement: Requirement): number {
  const count = requirement.payload?.count
  if (isInteger(count)) return count
  return requirement.min_selections ?? 0
}

function normalizeAddPick(
  requirement: Requirement,
  pick: FeaturePick | null,
): FeaturePick | null {
  if (!pick) return null
  const options = Array.isArray(requirement.options) ? requirement.options : []
  const option = options.find((row) => row.ref === pick.ref)
  if (!option) return null
  const binds = featureBindOptions(option)
  if (binds.length === 0) {
    return pick.object_ref ? null : pick
  }
  if (!pick.object_ref) return null
  const bind = binds.find((row) => row.value === pick.object_ref)
  if (!bind || !bind.available) return null
  return pick
}

/**
 * Add/remove one option pick for a feature choice slot. Bound options need
 * `objectRef` (an available bind candidate); plain options reject one.
 */
export function toggleFeatureOption(
  requirement: Requirement,
  draft: WorkbenchDraft,
  ref: string,
  objectRef = '',
): Record<string, unknown> | null {
  const slot = featureSlot(requirement)
  if (!slot) return null
  const options = Array.isArray(requirement.options) ? requirement.options : []
  const option = options.find((row) => row.ref === ref)
  if (!option) return null
  const binds = featureBindOptions(option)
  const object = textOf(objectRef)
  if (binds.length > 0) {
    if (!object) return null
    const bind = binds.find((row) => row.value === object)
    if (!bind || !bind.available) return null
  } else if (object) {
    return null
  }
  const count = requiredCount(requirement)
  const records = readRecords(draft)
  const index = records.findIndex((record) => sameSlot(record, slot))
  const current = index >= 0 ? featurePicks(records[index]) : []
  const exists = current.some((pick) => pick.ref === ref && pick.object_ref === object)
  let nextPicks: FeaturePick[]
  if (exists) {
    nextPicks = current.filter((pick) => !(pick.ref === ref && pick.object_ref === object))
  } else {
    if (count <= 0 || current.length >= count) return null
    nextPicks = [...current, { ref, object_ref: object }]
  }
  const nextRaw = nextPicks.map(pickToRaw)
  const nextRecords = records.map((record) => (
    sameSlot(record, slot)
      ? { ...record, selected_refs: nextRaw }
      : record
  ))
  const choices = { ...readChoices(draft) }
  if (nextRaw.length === 0) {
    const filtered = index >= 0
      ? nextRecords.filter((_, position) => position !== index)
      : nextRecords
    if (filtered.length > 0) choices.feature_choices = filtered
    else delete choices.feature_choices
  } else if (index >= 0) {
    choices.feature_choices = nextRecords
  } else {
    choices.feature_choices = [
      ...nextRecords,
      { owner: slot.owner, feature_id: slot.feature_id, choice_id: slot.choice_id, selected_refs: nextRaw },
    ]
  }
  return choices
}

function normalizeReplaceOption(raw: unknown): FeatureReplaceOption | null {
  let ref = ''
  let objectRef = ''
  let name = ''
  let bindingName = ''
  if (typeof raw === 'string') {
    ref = raw
  } else if (isPlainObject(raw)) {
    ref = textOf(raw.ref)
    objectRef = textOf(raw.object_ref)
    name = textOf(raw.name)
    bindingName = textOf(raw.binding_name)
  }
  if (!ref) return null
  return {
    ref,
    object_ref: objectRef,
    name: name || labelFromRef(ref),
    binding_name: bindingName || (objectRef ? labelFromRef(objectRef) : ''),
  }
}

export function featureReplaceState(requirement: Requirement): FeatureReplaceState {
  const raw = requirement.payload?.replace
  if (!isPlainObject(raw)) return { count: 0, drop_options: [], add_options: [] }
  const rows = (value: unknown): FeatureReplaceOption[] => {
    if (!Array.isArray(value)) return []
    return value
      .map(normalizeReplaceOption)
      .filter((row): row is FeatureReplaceOption => row !== null)
  }
  return {
    count: isInteger(raw.count) ? raw.count : 0,
    drop_options: rows(raw.drop_options),
    add_options: rows(raw.add_options),
  }
}

export function featureReplaceSelection(draft: WorkbenchDraft): FeatureReplaceSelection {
  const raw = readChoices(draft).feature_choice_replace
  if (!isPlainObject(raw)) return { drop: null, add: null }
  return {
    drop: parseFeaturePick(raw.drop),
    add: parseFeaturePick(raw.add),
  }
}

/**
 * Write the pool replacement pair. Only a complete, legal pair is stored;
 * anything partial (or an add whose required binding is missing) clears the key.
 */
export function setFeatureReplace(
  requirement: Requirement,
  draft: WorkbenchDraft,
  input: FeatureReplaceInput,
): Record<string, unknown> {
  const choices = { ...readChoices(draft) }
  const drop = parseFeaturePick(input.drop)
  const add = normalizeAddPick(requirement, parseFeaturePick(input.add))
  if (drop && add) {
    choices.feature_choice_replace = {
      drop: pickToRaw(drop),
      add: pickToRaw(add),
    }
  } else {
    delete choices.feature_choice_replace
  }
  return choices
}

export function featureStatus(requirement: Requirement, draft: WorkbenchDraft): FeatureStatus {
  const count = requiredCount(requirement)
  const picks = featurePicks(featureRecord(requirement, draft))
  if (picks.length !== count) return 'incomplete'
  const selection = featureReplaceSelection(draft)
  if (Boolean(selection.drop) !== Boolean(selection.add)) return 'incomplete'
  return 'complete'
}
