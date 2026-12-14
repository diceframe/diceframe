import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import type { JsonObject, RulesetCombatAction, RulesetGameplayView } from '@/api/types'
import { gridCellKey, type BattleToken } from '@/features/rulesets/dnd2024/combat/hud/battleView'
import { useGridCombat } from '@/features/rulesets/dnd2024/combat/hud/useGridCombat'

/**
 * S0-GEO13: the server's reachable set is the click gate.
 *
 * The composable used to compute the set itself and refuse clicks outside it.
 * That approximation is a chebyshev radius minus walls with no path search and
 * no difficult terrain, so it refuses legal moves — and a gate that refuses is
 * worse than a map that only hints. These cases pin the handover: when the
 * projection carries `reachable`, it decides; when it does not, the old
 * approximation is what is left.
 */

type CombatView = RulesetGameplayView['combat']

function token(id: string, x: number, y: number, isCurrent = false): BattleToken {
  return {
    id, name: id, side: isCurrent ? 'ally' : 'enemy',
    hp: 10, maxHp: 10, hpRatio: 1, tempHp: 0,
    conditions: [], coord: { x, y },
    isCurrent, isDefeated: false, isDying: false, isOwn: isCurrent,
    zoneIds: [],
  }
}

/** A two-cell wall on the line between (3,5) and (5,5), in cell units. */
const WALL = { x0: 3, y0: 5, x1: 5, y1: 5 }

function combatView(reachable?: { budget_ft: number; cells: Record<string, number> }): CombatView {
  return {
    status: 'active', round: 1, turn_index: 0,
    current_actor_id: 'player:gm', initiative: ['player:gm', 'enemy:goblin-1'],
    position_mode: 'grid',
    board: {
      id: 'scene:test', width: 6, height: 6, cell_size: 5,
      distance_metric: 'dnd2024', walls: [WALL],
    },
    spatial_position: {
      'player:gm': { x: 4, y: 4 },
      'enemy:goblin-1': { x: 1, y: 1 },
    },
    economy: { movement: 15 },
    reactions: {},
    pending_decisions: [],
    actors: [],
    ...(reachable ? { reachable } : {}),
  } as unknown as CombatView
}

function setup(reachable?: { budget_ft: number; cells: Record<string, number> }) {
  const mover = token('player:gm', 4, 4, true)
  return useGridCombat({
    combat: ref(combatView(reachable)),
    // 5 feet left is enough for a straight step and *not* for the detour, so the
    // local approximation cannot reach the cell behind the wall.
    moveAction: ref({
      type: 'move', label: 'Move', actor_id: 'player:gm',
      expected_version: 1, movement_remaining: 5,
    } as RulesetCombatAction),
    tokens: ref([mover, token('enemy:goblin-1', 1, 1)]),
    currentToken: ref(mover),
    isOwnTurn: ref(true),
    placeable: ref(null),
    selectDockTab: () => {},
    stage: (_payload: JsonObject) => {},
    t: (key: string) => key,
    copy: ref({ move: 'Move', feet: 'ft' }),
  })
}

const BEHIND_THE_WALL = gridCellKey(4, 5)

describe('grid reachable authority (S0-GEO13)', () => {
  it('accepts a click the local approximation refuses when the server says it is reachable', () => {
    const grid = setup({ budget_ft: 15, cells: { [BEHIND_THE_WALL]: 15, [gridCellKey(4, 3)]: 5 } })

    expect(grid.reachable.has(BEHIND_THE_WALL)).toBe(true)
    grid.chooseCell({ x: 4, y: 5 })
    expect(grid.selectedCell).toEqual({ x: 4, y: 5 })
  })

  it('still refuses that cell when the server projects nothing', () => {
    const grid = setup()

    // The wall blocks the straight segment and 5 feet is not enough to walk
    // around it: the fallback reaches what it always reached.
    expect(grid.reachable.has(BEHIND_THE_WALL)).toBe(false)
    grid.chooseCell({ x: 4, y: 5 })
    expect(grid.selectedCell).toBeNull()
  })

  it('does not invent cells the server did not name', () => {
    // (3,4) is one open step away, so the old approximation would offer it; the
    // server's set is deliberately smaller here and must win.
    const grid = setup({ budget_ft: 15, cells: { [BEHIND_THE_WALL]: 15 } })

    expect(grid.reachable.has(gridCellKey(3, 4))).toBe(false)
    grid.chooseCell({ x: 3, y: 4 })
    expect(grid.selectedCell).toBeNull()
  })

  it('keeps an empty set when it is not my turn', () => {
    const mover = token('player:gm', 4, 4, true)
    const grid = useGridCombat({
      combat: ref(combatView({ budget_ft: 15, cells: { [BEHIND_THE_WALL]: 15 } })),
      moveAction: ref({
        type: 'move', label: 'Move', actor_id: 'player:gm',
        expected_version: 1, movement_remaining: 15,
      } as RulesetCombatAction),
      tokens: ref([mover]),
      currentToken: ref(mover),
      isOwnTurn: ref(false),
      placeable: ref(null),
      selectDockTab: () => {},
      stage: (_payload: JsonObject) => {},
      t: (key: string) => key,
      copy: ref({ move: 'Move', feet: 'ft' }),
    })

    expect(grid.reachable.size).toBe(0)
  })

  it('honours an empty server reachable set instead of falling back to local heuristic', () => {
    const grid = setup({ budget_ft: 5, cells: {} })

    expect(grid.reachable.size).toBe(0)
    grid.chooseCell({ x: 3, y: 4 })
    expect(grid.selectedCell).toBeNull()
  })

  it('reads moveCost from the server reachable table when present', () => {
    const grid = setup({ budget_ft: 15, cells: { [BEHIND_THE_WALL]: 15 } })

    grid.chooseCell({ x: 4, y: 5 })
    expect(grid.moveCost).toBe(15)
  })
})
