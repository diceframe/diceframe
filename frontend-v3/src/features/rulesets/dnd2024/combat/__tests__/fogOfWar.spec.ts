import { describe, expect, it } from 'vitest'
import type { BattleToken } from '../battleView'
import { buildMoveFootprints, computeVisibleCells, hasLineOfSight } from '../fogOfWar'
import type { RulesetGridBoard } from '../types'

describe('tactical combat fog of war & footprint pathing', () => {
  it('blocks line of sight behind closed walls and allows sight through open doors', () => {
    const closedWall = [{ x0: 2, y0: 0, x1: 2, y1: 5 }]
    expect(hasLineOfSight({ x: 1, y: 2 }, { x: 3, y: 2 }, closedWall)).toBe(false)
    expect(hasLineOfSight({ x: 1, y: 2 }, { x: 1, y: 4 }, closedWall)).toBe(true)

    const openDoor = [{ x0: 2, y0: 0, x1: 2, y1: 5, door: true, door_state: 'open' }]
    expect(hasLineOfSight({ x: 1, y: 2 }, { x: 3, y: 2 }, openDoor)).toBe(true)
  })

  it('lets line of sight pass a wall whose blocks_sight channel is false', () => {
    const sightWindow = [{ x0: 2, y0: 0, x1: 2, y1: 5, blocks_sight: false, blocks_light: true }]
    expect(hasLineOfSight({ x: 1, y: 2 }, { x: 3, y: 2 }, sightWindow)).toBe(true)
    const solid = [{ x0: 2, y0: 0, x1: 2, y1: 5, blocks_sight: true }]
    expect(hasLineOfSight({ x: 1, y: 2 }, { x: 3, y: 2 }, solid)).toBe(false)
  })

  it('computes visible cells from allied tokens and respects server visible_cells override', () => {
    const board: RulesetGridBoard & { visible_cells?: string[] } = {
      id: 'b1',
      width: 6,
      height: 6,
      walls: [{ x0: 3, y0: 0, x1: 3, y1: 6 }],
    }
    const hero: BattleToken = {
      id: 'player:1',
      name: 'Aria',
      side: 'ally',
      coord: { x: 1, y: 2 },
      hp: 20,
      maxHp: 20,
      tempHp: 0,
      hpRatio: 1,
      isCurrent: true,
      isDefeated: false,
      isDying: false,
      isOwn: true,
      zoneIds: [],
      conditions: [],
    }
    const vis = computeVisibleCells(board, [hero], 10)
    expect(vis.has('1,2')).toBe(true)
    expect(vis.has('2,2')).toBe(true)
    expect(vis.has('4,2')).toBe(false)

    const serverBoard = { ...board, visible_cells: ['0,0', '5,5'] }
    const serverVis = computeVisibleCells(serverBoard, [hero], 10)
    expect([...serverVis].sort()).toEqual(['0,0', '5,5'])
  })

  it('builds step-by-step movement footprint coordinates', () => {
    expect(buildMoveFootprints({ x: 1, y: 1 }, { x: 4, y: 3 })).toEqual([
      { x: 2, y: 2 },
      { x: 3, y: 3 },
      { x: 4, y: 3 },
    ])
  })
})
