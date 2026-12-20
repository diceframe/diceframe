import { ABILITY_KEYS, type AbilityKey, type WorkbenchDraft } from './draft'
import { isPlainObject } from './draft'
import type { AbilitiesRequirement, AbilityMethodSpec, Requirement } from './types.gen'

const ABILITY_LABEL_KEYS: Record<AbilityKey, string> = {
  str: 'attrStrength',
  dex: 'attrDexterity',
  con: 'attrConstitution',
  int: 'attrIntelligence',
  wis: 'attrWisdom',
  cha: 'attrCharisma',
}

export interface PointBuySummary {
  budget: number
  used: number
  remaining: number
}

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

/** Reuse the shared ability name keys instead of duplicating six new locale entries. */
export function abilityLabelKey(key: AbilityKey): string {
  return ABILITY_LABEL_KEYS[key]
}

function abilitiesOf(requirement: Requirement): AbilitiesRequirement | null {
  return requirement.abilities ?? null
}

/**
 * Chosen method when the draft names one the requirement offers, otherwise the
 * server default as a read-only view (never written back to the draft).
 */
export function effectiveAbilityMethod(
  requirement: Requirement,
  draft: WorkbenchDraft,
): AbilityMethodSpec | null {
  const abilities = abilitiesOf(requirement)
  const methods = Array.isArray(abilities?.methods) ? abilities!.methods : []
  const chosen = draft.ability_method
  if (typeof chosen === 'string') {
    const found = methods.find((method) => method.id === chosen)
    if (found) return found
  }
  const fallbackId = abilities?.default_method
  if (typeof fallbackId === 'string') {
    const fallback = methods.find((method) => method.id === fallbackId)
    if (fallback) return fallback
  }
  return null
}

/**
 * Standard-array options for one ability: the array sorted ascending, minus every
 * value already claimed by the other five abilities (multiset subtraction, so a
 * duplicated value leaves one copy available).
 */
export function standardArrayOptions(
  method: AbilityMethodSpec,
  base: Record<string, unknown>,
  key: AbilityKey,
): number[] {
  const values = Array.isArray(method.values) ? method.values.filter(isInteger) : []
  const counts = new Map<number, number>()
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1)
  for (const other of ABILITY_KEYS) {
    if (other === key) continue
    const used = base[other]
    if (!isInteger(used)) continue
    const remaining = counts.get(used) ?? 0
    if (remaining > 0) counts.set(used, remaining - 1)
  }
  return [...counts.entries()]
    .filter(([, remaining]) => remaining > 0)
    .map(([value]) => value)
    .sort((a, b) => a - b)
}

export function pointBuySummary(
  method: AbilityMethodSpec,
  base: Record<string, unknown>,
): PointBuySummary | null {
  const budget = method.budget
  if (!isInteger(budget)) return null
  const costs = method.costs
  if (!isPlainObject(costs)) return null
  let used = 0
  for (const key of ABILITY_KEYS) {
    const value = base[key]
    if (!isInteger(value)) return null
    const cost = costs[String(value)]
    if (typeof cost !== 'number' || !Number.isFinite(cost)) return null
    used += cost
  }
  return { budget, used, remaining: budget - used }
}

/** Selectable pool values for one ability: ascending, plus the current score when it is an integer. */
export function rollPoolOptions(
  values: readonly number[],
  base: Record<string, unknown>,
  key: AbilityKey,
): number[] {
  const pool = new Set<number>()
  for (const value of values) if (isInteger(value)) pool.add(value)
  const current = base[key]
  if (isInteger(current)) pool.add(current)
  return [...pool].sort((a, b) => a - b)
}

/**
 * Assign one rolled-pool value to an ability. When the value already belongs to
 * another ability, swap the two; returns `null` for invalid input so callers
 * never write a partial/invalid score map.
 */
export function assignPoolValue(
  values: readonly number[],
  base: Record<string, unknown>,
  key: AbilityKey,
  value: number,
): Partial<Record<AbilityKey, number>> | null {
  if (!Array.isArray(values) || values.length !== ABILITY_KEYS.length) return null
  if (!values.every(isInteger)) return null
  if (!isInteger(value) || !values.includes(value)) return null
  const source = isPlainObject(base) ? base : {}
  for (const other of ABILITY_KEYS) {
    const current = source[other]
    if (current === undefined || current === null) continue
    if (!isInteger(current)) return null
  }
  const occupiedBy = ABILITY_KEYS.find((other) => other !== key && source[other] === value)
  if (occupiedBy === undefined) {
    return { [key]: value }
  }
  const own = source[key]
  if (!isInteger(own) || !values.includes(own)) return null
  return { [occupiedBy]: own, [key]: value }
}
