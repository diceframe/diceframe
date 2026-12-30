import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetBranchOption } from '@/features/rulesets/contracts/playContract'
import { removeConditionSelectionValid, type RemovalTargetLike } from '../removal/removalCondition'

export type WishBranchOption = RulesetBranchOption

export interface WishReplicateOption {
  spell_ref: string
  name: string
  level?: number
  mode?: string
  target_side?: string
  target_scope?: string
  target_count?: number
  target_kind?: string
  required_targets?: boolean
  available_slot_levels?: number[]
  resist_choice?: string[]
  damage_type_choice?: string[]
  remove_condition_choices?: string[]
}

export interface WishPayloadFields {
  branch: string
  replicate?: JsonRecord
  wish_text?: string
}

export interface WishBranchState {
  branch: string
  replicateRef: string
  wishText: string
  targetId: string
  declarationLabel: string
  damageType: string
  resistType: string
  removeCondition: string
}

export const MAX_WISH_TEXT = 2000
export const WISH_BRANCH_DUPLICATE = 'duplicate_spell'

export const WISH_BRANCH_LABEL_KEYS: Record<string, string> = {
  duplicate_spell: 'wishBranchDuplicateSpell',
  object_creation: 'wishBranchObjectCreation',
  instant_health: 'wishBranchInstantHealth',
  resistance: 'wishBranchResistance',
  spell_immunity: 'wishBranchSpellImmunity',
  sudden_learning: 'wishBranchSuddenLearning',
  roll_redo: 'wishBranchRollRedo',
  reshape_reality: 'wishBranchReshapeReality',
}

export function wishBranchLabelKey(id: string): string {
  return WISH_BRANCH_LABEL_KEYS[id] || ''
}

export function wishBranchLabel(id: string, t: (key: string) => string): string {
  const key = WISH_BRANCH_LABEL_KEYS[String(id || '')] || ''
  return key ? t(key) : String(id || '')
}

export function initialWishBranchState(): WishBranchState {
  return {
    branch: '',
    replicateRef: '',
    wishText: '',
    targetId: '',
    declarationLabel: '',
    damageType: '',
    resistType: '',
    removeCondition: '',
  }
}

export function findWishBranch(
  branches: WishBranchOption[] | null | undefined, id: string,
): WishBranchOption | null {
  return (branches || []).find(option => option.id === id) || null
}

export function isWishDuplicate(
  branches: WishBranchOption[] | null | undefined, branchId: string,
): boolean {
  const option = findWishBranch(branches, branchId)
  return option ? option.route === WISH_BRANCH_DUPLICATE : branchId === WISH_BRANCH_DUPLICATE
}

export function wishTextIsRequired(
  branches: WishBranchOption[] | null | undefined, branchId: string,
): boolean {
  return findWishBranch(branches, branchId)?.player_text === 'required'
}

export function wishTextValid(
  text: string, branches: WishBranchOption[] | null | undefined, branchId: string,
): boolean {
  if (text.length > MAX_WISH_TEXT) return false
  return !(wishTextIsRequired(branches, branchId) && !text.trim())
}

interface ReplicateLike {
  spell_ref?: string
  mode?: string
  target_scope?: string
  target_kind?: string
  required_targets?: boolean
  damage_type_choice?: string[]
  resist_choice?: string[]
  remove_condition_choices?: string[]
}

/** Replicate payload for field / item Wish duplication (single-target fields only). */
export function buildSimpleReplicate(
  state: WishBranchState, option: ReplicateLike | null | undefined, actorId: string,
): JsonRecord | null {
  const spellRef = String(option?.spell_ref || '')
  if (!spellRef) return null
  const replicate: JsonRecord = { spell_ref: spellRef }
  if (option?.mode === 'adjudication') {
    if (option.required_targets) {
      const label = state.declarationLabel.trim()
      if (!label) return null
      replicate.declarations = [{ kind: option.target_kind || 'object', label }]
    }
    return replicate
  }
  const target = option?.target_scope === 'self'
    ? (actorId || state.targetId || 'self')
    : state.targetId
  if (!target) return null
  replicate.target_id = target
  if (state.damageType && option?.damage_type_choice?.includes(state.damageType)) {
    replicate.damage_type = state.damageType
  }
  if (state.resistType && option?.resist_choice?.includes(state.resistType)) {
    replicate.resist_type = state.resistType
  }
  if (option?.remove_condition_choices?.length) {
    if (!state.removeCondition || !option.remove_condition_choices.includes(state.removeCondition)) {
      return null
    }
    replicate.remove_condition = state.removeCondition
  }
  return replicate
}

const STRIPPED_COMBAT_REPLICATE_KEYS = new Set([
  'type', 'actor_id', 'slot_level', 'origin_actor_id',
  'spend_luck', 'overchannel', 'metamagic', 'ritual',
])

/** Strip outer-cast envelope keys from a buildCastPayload result for `replicate`. */
export function combatReplicateFromCast(sub: JsonRecord | null | undefined): JsonRecord | null {
  if (!sub || typeof sub.spell_ref !== 'string' || !sub.spell_ref) return null
  const replicate: JsonRecord = {}
  for (const [key, value] of Object.entries(sub)) {
    if (!STRIPPED_COMBAT_REPLICATE_KEYS.has(key)) replicate[key] = value
  }
  return replicate
}

export function wishBranchStateValid(
  state: WishBranchState,
  branches: WishBranchOption[] | null | undefined,
  replicateOptions: ReplicateLike[] | null | undefined,
  context: 'combat' | 'field' | 'item' = 'combat',
  targets?: readonly RemovalTargetLike[],
  actorId?: string,
): boolean {
  if (!branches?.length || !findWishBranch(branches, state.branch)) return false
  if (!isWishDuplicate(branches, state.branch)) {
    return wishTextValid(state.wishText, branches, state.branch)
  }
  const option = (replicateOptions || []).find(row => row.spell_ref === state.replicateRef) || null
  if (!option) return false
  if (context === 'combat') return true
  if (option.remove_condition_choices?.length && targets) {
    const resolvedTarget = option.target_scope === 'self'
      ? (actorId || state.targetId)
      : state.targetId
    if (!removeConditionSelectionValid(option.remove_condition_choices, state.removeCondition, resolvedTarget, targets)) {
      return false
    }
  }
  return buildSimpleReplicate(state, option, actorId || '') !== null
}

/** Outer wish payload fields (`branch` + `replicate` or `wish_text`) for any context. */
export function buildWishPayloadFields(input: {
  state: WishBranchState
  branches: WishBranchOption[] | null | undefined
  replicateOptions?: ReplicateLike[] | null
  context: 'combat' | 'field' | 'item'
  actorId: string
  combatSubPayload?: JsonRecord | null
  combatDeclarationLabel?: string
}): WishPayloadFields | null {
  const { state, branches } = input
  if (!findWishBranch(branches, state.branch)) return null
  if (isWishDuplicate(branches, state.branch)) {
    let replicate: JsonRecord | null
    if (input.context === 'combat') {
      const option = (input.replicateOptions || []).find(row => row.spell_ref === state.replicateRef)
      if (option?.mode === 'adjudication') {
        const label = (input.combatDeclarationLabel || state.declarationLabel).trim()
        if (option.required_targets && !label) return null
        replicate = { spell_ref: String(option.spell_ref) }
        if (option.required_targets) {
          replicate.declarations = [{ kind: option.target_kind || 'object', label }]
        }
      } else {
        replicate = combatReplicateFromCast(input.combatSubPayload)
      }
    } else {
      const option = (input.replicateOptions || []).find(row => row.spell_ref === state.replicateRef)
      replicate = buildSimpleReplicate(state, option, input.actorId)
    }
    if (!replicate) return null
    return { branch: state.branch, replicate }
  }
  if (!wishTextValid(state.wishText, branches, state.branch)) return null
  return { branch: state.branch, wish_text: state.wishText.trim() }
}

/** Full top-level combat `cast_spell` payload for a branch spell (e.g. Wish). */
export function buildCombatWishPayload(
  spell: { spell_ref: string; level?: number; branches?: WishBranchOption[]; replicate_options?: WishReplicateOption[] },
  actorId: string,
  state: WishBranchState,
  innerCastPayload: JsonRecord | null,
): JsonRecord | null {
  const option = (spell.replicate_options || []).find(row => row.spell_ref === state.replicateRef)
  const fields = buildWishPayloadFields({
    state,
    branches: spell.branches,
    replicateOptions: spell.replicate_options || [],
    context: 'combat',
    actorId,
    combatSubPayload: option?.mode === 'adjudication' ? null : innerCastPayload,
  })
  if (!fields) return null
  return {
    type: 'cast_spell',
    actor_id: actorId,
    spell_ref: spell.spell_ref,
    slot_level: Number(spell.level ?? 9) || 9,
    ...fields,
  }
}

/** Field `cast_spell` payload for a branch spell (`replicate` holds field target/declarations). */
export function buildFieldWishCastPayload(
  spell: { spell_ref: string; level?: number; branches?: WishBranchOption[]; replicate_options?: WishReplicateOption[] },
  actorRef: string,
  state: WishBranchState,
): JsonRecord | null {
  const fields = buildWishPayloadFields({
    state,
    branches: spell.branches,
    replicateOptions: spell.replicate_options || [],
    context: 'field',
    actorId: actorRef,
  })
  if (!fields) return null
  return {
    type: 'cast_spell',
    actor_id: actorRef,
    spell_ref: spell.spell_ref,
    slot_level: Number(spell.level ?? 9) || 9,
    ...fields,
  }
}
