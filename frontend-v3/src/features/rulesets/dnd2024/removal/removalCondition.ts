export interface RemovalTargetLike {
  actor_id: string
  conditions?: Record<string, unknown>
}

export const REMOVAL_CONDITION_LABEL_KEYS: Record<string, string> = {
  blinded: 'removalCondBlinded',
  deafened: 'removalCondDeafened',
  paralyzed: 'removalCondParalyzed',
  poisoned: 'removalCondPoisoned',
}

export function removalConditionLabel(code: string, t: (key: string) => string): string {
  const key = REMOVAL_CONDITION_LABEL_KEYS[code]
  return key ? t(key) : code.replaceAll('_', ' ')
}

/**
 * Condition codes among `choices` that the selected target currently holds.
 * Only the chosen target's live conditions are offered (server still re-checks).
 */
export function removableConditionCodes(
  choices: readonly string[] | undefined,
  targetId: string,
  targets: readonly RemovalTargetLike[],
): string[] {
  if (!choices?.length || !targetId) return []
  const target = targets.find(row => row.actor_id === targetId)
  const conditions = target?.conditions
  if (!conditions || typeof conditions !== 'object') return []
  return choices.filter(code => Object.prototype.hasOwnProperty.call(conditions, code))
}

export function removeConditionSelectionValid(
  choices: readonly string[] | undefined,
  selected: string,
  targetId: string,
  targets: readonly RemovalTargetLike[],
): boolean {
  if (!choices?.length) return true
  return Boolean(selected) && removableConditionCodes(choices, targetId, targets).includes(selected)
}
