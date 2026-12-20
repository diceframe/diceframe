import { ABILITY_KEYS, type AbilityKey } from './draft'
import { isPlainObject, setDraftPath, type WorkbenchDraft } from './draft'
import type { AbilityRoll, Requirement } from './types.gen'

export const MAX_ABILITY_ROLL_HISTORY = 20

/** State of the rolled-ability path only; manual records are labelled by `evaluation.ability_status`. */
export type AbilityRollState = 'idle' | 'rolled' | 'assigned' | 'adjusted'

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

export function isAbilityScores(value: unknown): value is Record<AbilityKey, number> {
  if (!isPlainObject(value)) return false
  return ABILITY_KEYS.every((key) => isInteger(value[key]))
}

export function isValidManualValues(values: unknown): values is number[] {
  return (
    Array.isArray(values)
    && values.length === ABILITY_KEYS.length
    && values.every((value) => isInteger(value) && value >= 3 && value <= 18)
  )
}

function sortedNumbers(values: readonly number[]): number[] {
  return [...values].sort((a, b) => a - b)
}

/** Multiset equality (duplicates matter: `[16,14,14,...]` != `[16,16,14,...]`). */
export function abilityMultisetMatches(values: readonly number[], base: Record<AbilityKey, number>): boolean {
  if (values.length !== ABILITY_KEYS.length) return false
  const left = sortedNumbers(values)
  const right = sortedNumbers(ABILITY_KEYS.map((key) => base[key]))
  return left.every((value, index) => value === right[index])
}

export function abilityRollState(draft: WorkbenchDraft): AbilityRollState {
  if (draft.ability_method !== 'rolled') return 'idle'
  const raw = draft.ability_roll
  if (!isPlainObject(raw) || raw.mode !== 'rolled') return 'idle'
  const values = raw.values
  if (!Array.isArray(values) || !values.every(isInteger)) return 'idle'
  if (!isAbilityScores(draft.base_abilities)) return 'rolled'
  return abilityMultisetMatches(values, draft.base_abilities) ? 'assigned' : 'adjusted'
}

export function abilityRollHistory(draft: WorkbenchDraft): AbilityRoll[] {
  const raw = draft.ability_roll_history
  if (!Array.isArray(raw)) return []
  return raw.filter((row) => isPlainObject(row)) as unknown as AbilityRoll[]
}

function pushRollHistory(draft: WorkbenchDraft): { history: AbilityRoll[]; changed: boolean } {
  const history = abilityRollHistory(draft)
  const previous = draft.ability_roll
  if (!isPlainObject(previous) || previous.mode !== 'rolled') {
    return { history, changed: false }
  }
  const appended = [...history, previous as unknown as AbilityRoll]
  const trimmed = appended.length > MAX_ABILITY_ROLL_HISTORY
    ? appended.slice(appended.length - MAX_ABILITY_ROLL_HISTORY)
    : appended
  return { history: trimmed, changed: true }
}

/**
 * Store a fresh server roll: old rolled records move to history (last 20),
 * `base_abilities` is NEVER touched (a reroll must not overwrite assignments).
 */
export function withRollResult(draft: WorkbenchDraft, record: AbilityRoll): WorkbenchDraft {
  const { history, changed } = pushRollHistory(draft)
  let next = setDraftPath(draft, 'ability_roll', record)
  if (changed) next = setDraftPath(next, 'ability_roll_history', history)
  return next
}

export function withManualRecord(draft: WorkbenchDraft, values: number[]): WorkbenchDraft {
  const record: AbilityRoll = {
    mode: 'manual',
    roll_id: null,
    formula: null,
    rolls: [],
    values: [...values],
  }
  return setDraftPath(draft, 'ability_roll', record)
}

export function recommendedAssignment(
  requirement: Requirement | null | undefined,
): Record<AbilityKey, number> | null {
  const raw = requirement?.abilities?.recommended_values
  if (!isPlainObject(raw)) return null
  const out = {} as Record<AbilityKey, number>
  for (const key of ABILITY_KEYS) {
    const value = raw[key]
    if (!isInteger(value)) return null
    out[key] = value
  }
  return out
}

/**
 * Explicitly give up the roll record: turn `ability_roll` into a manual record
 * carrying the current `base_abilities` (in ABILITY_KEYS order) and archive the
 * old rolled record in history. Returns `null` when base scores are not usable.
 */
export function abandonRollRecord(draft: WorkbenchDraft): WorkbenchDraft | null {
  const base = draft.base_abilities
  if (!isAbilityScores(base)) return null
  const values = ABILITY_KEYS.map((key) => base[key])
  if (!isValidManualValues(values)) return null
  const { history, changed } = pushRollHistory(draft)
  let next = setDraftPath(draft, 'ability_roll', {
    mode: 'manual',
    roll_id: null,
    formula: null,
    rolls: [],
    values,
  } satisfies AbilityRoll)
  if (changed) next = setDraftPath(next, 'ability_roll_history', history)
  return next
}
