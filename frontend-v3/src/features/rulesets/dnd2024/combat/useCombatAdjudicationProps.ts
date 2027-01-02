import { computed, type ComputedRef } from 'vue'
import type { RulesetAdjudication, RulesetCombatActor, RulesetCombatState } from '@/features/rulesets/contracts/playContract'

export interface AdjudicationPanelProps {
  adjudications: RulesetAdjudication[]
  isGm: boolean
  busy: boolean
  actors: Array<{ actor_id: string; name?: string }>
  doorWalls: Array<{ id: string }>
  stateVersion: number
}

/** Derive authoritative GM adjudication controls from the current combat projection. */
export function useCombatAdjudicationProps(source: () => {
  adjudications: RulesetAdjudication[]
  actors: RulesetCombatActor[]
  combat: RulesetCombatState | null
  isGm: boolean
  busy: boolean
  stateVersion: number
}): ComputedRef<AdjudicationPanelProps> {
  return computed(() => {
    const ctx = source()
    const doorWalls = (ctx.combat?.board?.walls || [])
      .filter(wall => Boolean(wall.door && wall.id))
      .map(wall => ({ id: String(wall.id) }))
    return {
      adjudications: ctx.adjudications,
      isGm: ctx.isGm,
      busy: ctx.busy,
      actors: ctx.actors.map(actor => ({ actor_id: actor.actor_id, name: actor.name })),
      doorWalls,
      stateVersion: ctx.stateVersion,
    }
  })
}
