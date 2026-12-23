import { effectScope, reactive, ref, type Ref } from 'vue'
import { describe, expect, it } from 'vitest'
import type { BattleToken } from '../battleView'
import type { PlaceableArea, GridCombatOptions } from '../useGridCombat'
import { useGridCombat } from '../useGridCombat'
import type { TeleportCast } from '../useTeleportCast'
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

  it('routes board clicks, range cells and markers to a construct placement', () => {
    const combat = ref<RulesetCombatState | null>(makeCombat(null))
    const cell = { x: 2, y: 2 }
    const picked: Array<[number, number]> = []
    const teleport = reactive({
      isTeleport: false,
      isSummon: false,
      isConstruct: true,
      rangeCells: new Set(['2,2']),
      usableCell: cell,
      usablePassengers: [],
      pick: (target: { x: number; y: number }) => {
        picked.push([target.x, target.y])
        return true
      },
      reset: () => {},
    })
    const options: GridCombatOptions = {
      ...makeOptions(combat),
      teleport: teleport as unknown as TeleportCast,
    }
    const scope = effectScope()
    const grid = scope.run(() => useGridCombat(options))!
    expect(grid.rangeCells?.has('2,2')).toBe(true)
    expect(grid.rangeGates).toBe(false)
    expect(grid.teleportCells).toEqual({ caster: cell, companions: [] })

    grid.chooseOrigin({ x: 2, y: 2 })
    expect(picked).toEqual([[2, 2]])
    expect(grid.originPoint).toBeNull()
    scope.stop()
  })
})
