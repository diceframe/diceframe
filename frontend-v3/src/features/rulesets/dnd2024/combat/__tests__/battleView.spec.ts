import { describe, expect, it } from 'vitest'
import {
  areaOverlay,
  battleDistance,
  battlefieldLayoutFor,
  buildBattleTokens,
  diagonalExtraCells,
  footprintApexes,
  gridCellKey,
  gridReachableCells,
  gridWallBlocks,
  movePriceFt,
  turnedApex,
} from '../battleView'
import type { RulesetGridBoard } from '../types'

describe('battleView geometry & reachability', () => {
  it('maps position modes to layout kinds safely', () => {
    expect(battlefieldLayoutFor('grid')).toBe('grid')
    expect(battlefieldLayoutFor('theater')).toBe('line')
    expect(battlefieldLayoutFor('unknown')).toBe('list')
  })

  it('computes Chebyshev grid distance and 1D theater distance', () => {
    expect(battleDistance({ x: 0, y: 0 }, { x: 3, y: 2 }, 5)).toBe(15)
    expect(battleDistance({ x: 10 }, { x: 35 })).toBe(25)
  })

  it('prices diagonal movement variants accurately', () => {
    expect(diagonalExtraCells('flat', 3)).toBe(0)
    expect(diagonalExtraCells('steep', 3)).toBe(3)
    expect(diagonalExtraCells('alternating', 2, 0)).toBe(1)
    expect(diagonalExtraCells('alternating', 2, 1)).toBe(1)
    expect(movePriceFt({ x: 0, y: 0 }, { x: 2, y: 2 }, 5, { mode: 'alternating', steps: 0 })).toBe(15)
    expect(movePriceFt({ x: 0, y: 0 }, { x: 2, y: 2 }, 5, { mode: 'steep', steps: 0 })).toBe(20)
  })

  it('respects closed walls and allows passing through open doors', () => {
    const walls = [
      { x0: 1, y0: 0, x1: 1, y1: 3, blocks_movement: true, door: false },
      { x0: 2, y0: 0, x1: 2, y1: 3, blocks_movement: true, door: true, door_state: 'open' },
    ]
    expect(gridWallBlocks(walls, { x: 0, y: 1 }, { x: 1, y: 1 })).toBe(true)
    expect(gridWallBlocks(walls, { x: 1, y: 1 }, { x: 2, y: 1 })).toBe(false)
  })

  it('computes reachable cells avoiding occupied tiles, walls, and charging terrain', () => {
    const board: RulesetGridBoard = {
      width: 5,
      height: 5,
      cell_size: 5,
      walls: [{ x0: 2, y0: 0, x1: 2, y1: 5, blocks_movement: true, door: false }],
      terrain: {
        difficult: [[1, 0]],
        deep_water: [[0, 1]],
      },
    }
    const tokens = buildBattleTokens([
      { actor_id: 'player:hero', name: 'Hero', kind: 'player', hp: 20, max_hp: 20, spatial_position: { x: 0, y: 0 } },
      { actor_id: 'enemy:goblin', name: 'Goblin', kind: 'enemy', hp: 7, max_hp: 7, spatial_position: { x: 1, y: 1 } },
    ], 'player:hero', 'hero')

    const cells = gridReachableCells(board, tokens, 'player:hero', 10)
    expect(cells.has(gridCellKey(1, 0))).toBe(true) // 5 + 5 difficult = 10 <= 10
    expect(cells.has(gridCellKey(0, 1))).toBe(true) // 5 + 5 water = 10 <= 10
    expect(cells.has(gridCellKey(1, 1))).toBe(false) // occupied by goblin
    expect(cells.has(gridCellKey(2, 0))).toBe(false) // blocked by wall
  })

  it('builds area overlays for sphere, cube, cone, and line', () => {
    expect(areaOverlay('sphere', 20, { x: 4.5, y: 4.5 }, 5)).toEqual({
      kind: 'circle', cx: 4.5, cy: 4.5, r: 4,
    })
    expect(areaOverlay('cube', 10, { x: 3, y: 3 }, 5)).toEqual({
      kind: 'rect', x: 2, y: 2, w: 2, h: 2,
    })
    const cone = areaOverlay('cone', 15, { x: 1, y: 0.5 }, 5, { degrees: 0 })
    expect(cone?.kind).toBe('polygon')
    if (cone?.kind === 'polygon') expect(cone.points).toHaveLength(3)

    const line = areaOverlay('line', 0, { x: 1, y: 0.5 }, 5, { degrees: 0, lengthFt: 30, widthFt: 5 })
    expect(line?.kind).toBe('polygon')
    if (line?.kind === 'polygon') expect(line.points).toHaveLength(4)
  })

  it('selects non-self-overlapping turned apex for a cone', () => {
    const [hero] = buildBattleTokens([
      { actor_id: 'player:hero', name: 'Hero', kind: 'player', hp: 20, max_hp: 20, spatial_position: { x: 2, y: 2 } },
    ], 'player:hero', 'hero')
    expect(footprintApexes(hero!)).toHaveLength(8)
    const apexEast = turnedApex(hero!, 'cone', 15, 5, { degrees: 0 })
    expect(apexEast).toEqual({ x: 3, y: 2.5 })
  })
})
