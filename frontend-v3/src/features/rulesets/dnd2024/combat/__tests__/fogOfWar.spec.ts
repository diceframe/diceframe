import { describe, expect, it } from 'vitest'
import { buildMoveFootprints, visibleCells } from '../fogOfWar'
import type { RulesetGridBoard } from '@/features/rulesets/contracts/playContract'

describe('tactical combat fog of war & footprint pathing', () => {
  it('reads server visible_cells strings and coordinate pairs', () => {
    const raw = ['0,0', '2,1', [3, 4] as [number, number]]
    expect([...visibleCells({ visible_cells: raw })].sort()).toEqual(['0,0', '2,1', '3,4'])
  })

  it('returns an empty set instead of computing visibility locally', () => {
    const board: RulesetGridBoard = {
      width: 6,
      height: 6,
      walls: [{ x0: 3, y0: 0, x1: 3, y1: 6 }],
    }
    expect(visibleCells(board).size).toBe(0)
    expect(visibleCells({ visible_cells: [] }).size).toBe(0)
  })

  it('builds step-by-step movement footprint coordinates', () => {
    expect(buildMoveFootprints({ x: 1, y: 1 }, { x: 4, y: 3 })).toEqual([
      { x: 2, y: 2 },
      { x: 3, y: 3 },
      { x: 4, y: 3 },
    ])
  })
})
