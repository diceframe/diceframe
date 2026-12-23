import { effectScope, ref, type Ref } from 'vue'
import { describe, expect, it } from 'vitest'
import type { BattleToken } from '../battleView'
import type { PlaceableArea, GridCombatOptions } from '../useGridCombat'
import { useGridCombat } from '../useGridCombat'
import type { RulesetCombatAction, RulesetCombatState } from '@/features/rulesets/contracts/playContract'

function makeCombat(reachable: RulesetCombatState['reachable']): RulesetCombatState {
  return {
    position_mode: 'grid',
    board: { width: 5, height: 5, cell_size: 5 },
    current_actor_id: 'player:hero',
    reachable,
  }
}

function makeOptions(combat: Ref<RulesetCombatState | null>): GridCombatOptions {
  return {
    combat,
    moveAction: ref<RulesetCombatAction | null>({
      type: 'move',
      actor_id: 'player:hero',
      movement_remaining: 15,
    }),
    tokens: ref<BattleToken[]>([]),
    currentToken: ref<BattleToken | null>(null),
    isOwnTurn: ref(true),
    placeable: ref<PlaceableArea | null>(null),
    selectDockTab: () => {},
    stage: () => {},
    t: (key: string) => key,
  }
}

describe('useGridCombat reachable gate', () => {
  it('uses only server reachable cells and never computes a local fallback', () => {
    const combat = ref<RulesetCombatState | null>(makeCombat(null))
    const scope = effectScope()
    const grid = scope.run(() => useGridCombat(makeOptions(combat)))!
    expect(grid.canMove).toBe(true)
    expect(grid.reachable.size).toBe(0)

    combat.value = makeCombat({ cells: { '1,0': 5, '2,0': 10 } })
    expect([...grid.reachable].sort()).toEqual(['1,0', '2,0'])

    combat.value = makeCombat(null)
    expect(grid.reachable.size).toBe(0)
    scope.stop()
  })
})
