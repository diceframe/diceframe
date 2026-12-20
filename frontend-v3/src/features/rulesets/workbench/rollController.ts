import type { ComputedRef, Ref } from 'vue'
import type { RollRequestOptions, WorkbenchApi } from './api'
import {
  abandonRollRecord as abandonRollRecordPure,
  isValidManualValues,
  recommendedAssignment,
  withRollResult,
  type AbilityRollState,
} from './abilityRoll'
import {
  ABILITY_KEYS,
  cloneDraft,
  getDraftPath,
  isPlainObject,
  setDraftPath,
  type AbilityKey,
  type WorkbenchDraft,
} from './draft'
import type { WorkbenchFailure } from './errors'
import { isAbortedError, workbenchFailureOf } from './requestController'
import type { CharacterPlan, Requirement } from './types.gen'
import type { RollAbilitiesOptions, RollAbilitiesResult } from './workbenchTypes'

export interface RollControllerContext {
  api: WorkbenchApi
  draft: Ref<WorkbenchDraft>
  plan: Ref<CharacterPlan | null>
  abilityRequirement: ComputedRef<Requirement | null>
  abilityRollState: ComputedRef<AbilityRollState>
  isRolling: Ref<boolean>
  lastError: Ref<WorkbenchFailure | null>
  isDisposed: () => boolean
  commitDraft: (next: WorkbenchDraft) => void
}

export interface RollController {
  rollAbilities(options?: RollAbilitiesOptions): Promise<RollAbilitiesResult>
  assignAbilities(map: Partial<Record<AbilityKey, number>>): boolean
  setBaseAbility(key: AbilityKey, value: number): boolean
  assignRecommendedAbilities(): boolean
  enterManualEntry(values: number[]): boolean
  abandonRollRecord(): boolean
}

function isAbilityKey(key: string): key is AbilityKey {
  return (ABILITY_KEYS as readonly string[]).includes(key)
}

export function createRollController(ctx: RollControllerContext): RollController {
  const {
    api,
    draft,
    plan,
    abilityRequirement,
    abilityRollState,
    isRolling,
    lastError,
    isDisposed,
    commitDraft,
  } = ctx

  async function rollAbilities(rollOptions: RollAbilitiesOptions = {}): Promise<RollAbilitiesResult> {
    if (isDisposed() || draft.value.ability_method !== 'rolled') return { status: 'failed' }
    if (isRolling.value) return { status: 'busy' }
    if (abilityRollState.value === 'adjusted' && rollOptions.confirmReplaceAdjusted !== true) {
      return { status: 'needs_confirm' }
    }
    isRolling.value = true
    try {
      const rollRequest: RollRequestOptions = { planId: plan.value?.plan_id ?? null }
      const record = await api.roll(rollRequest)
      if (isDisposed()) return { status: 'failed' }
      commitDraft(withRollResult(draft.value, record))
      return { status: 'rolled', roll: record }
    } catch (err) {
      if (isAbortedError(err)) return { status: 'failed' }
      const failure = workbenchFailureOf(err)
      lastError.value = failure
      return { status: 'failed', error: failure }
    } finally {
      isRolling.value = false
    }
  }

  function assignAbilities(map: Partial<Record<AbilityKey, number>>): boolean {
    if (isDisposed()) return false
    if (!isPlainObject(map)) throw new Error('assignAbilities expects an object')
    const baseRaw = isPlainObject(draft.value.base_abilities) ? draft.value.base_abilities : {}
    const nextBase: Record<string, unknown> = { ...baseRaw }
    for (const [key, value] of Object.entries(map)) {
      if (!isAbilityKey(key)) throw new Error(`unknown ability key: ${key}`)
      if (value === undefined) continue
      nextBase[key] = value
    }
    if (JSON.stringify(draft.value.base_abilities) === JSON.stringify(nextBase)) return false
    commitDraft(setDraftPath(draft.value, 'base_abilities', nextBase))
    return true
  }

  function setBaseAbility(key: AbilityKey, value: number): boolean {
    if (isDisposed()) return false
    if (!isAbilityKey(key)) throw new Error(`unknown ability key: ${String(key)}`)
    const oldValue = getDraftPath(draft.value, `base_abilities.${key}`)
    if (oldValue === value) return false
    commitDraft(setDraftPath(draft.value, `base_abilities.${key}`, value))
    return true
  }

  function assignRecommendedAbilities(): boolean {
    const assignment = recommendedAssignment(abilityRequirement.value)
    if (!assignment) return false
    return assignAbilities(assignment)
  }

  function enterManualEntry(values: number[]): boolean {
    if (isDisposed() || !isValidManualValues(values)) return false
    const scores = {} as Record<AbilityKey, number>
    ABILITY_KEYS.forEach((key, index) => {
      scores[key] = values[index]
    })
    let next = cloneDraft(draft.value)
    if (next.ability_method !== 'rolled') next = setDraftPath(next, 'ability_method', 'rolled')
    next = setDraftPath(next, 'ability_roll', {
      mode: 'manual',
      roll_id: null,
      formula: null,
      rolls: [],
      values: [...values],
    })
    next = setDraftPath(next, 'base_abilities', scores)
    if (JSON.stringify(next) === JSON.stringify(draft.value)) return true
    commitDraft(next)
    return true
  }

  function abandonRollRecord(): boolean {
    if (isDisposed()) return false
    const next = abandonRollRecordPure(draft.value)
    if (!next) return false
    commitDraft(next)
    return true
  }

  return {
    rollAbilities,
    assignAbilities,
    setBaseAbility,
    assignRecommendedAbilities,
    enterManualEntry,
    abandonRollRecord,
  }
}
