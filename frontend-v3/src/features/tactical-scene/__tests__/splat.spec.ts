import { coverRuns } from '../splatCover'
import { noiseField, solidCells } from '../splatMasks'
import { battlemapGenre } from '../battlemapGenre'
import { expect, it } from 'vitest'
import { buildProceduralMapCacheKey, extractProceduralMapSpec } from '../proceduralMapSpec'

it('invalidates rendered art when terrain moves without changing counts', () => {
  const spec = extractProceduralMapSpec({
    dimensions: { width: 800, height: 800 },
    flags: { diceframe: { procedural_battlemap: {}, board_terrain: { difficult: [[2, 3]] } } },
  })!
  expect(buildProceduralMapCacheKey(spec)).not.toBe(
    buildProceduralMapCacheKey({ ...spec, difficultCells: [[3, 2]] }),
  )
})

it('collapses a two-cell barricade perimeter into one run without end caps', () => {
  const walls = [[9,3,10,3], [9,5,10,5], [9,3,9,5], [10,3,10,5]]
    .map(([x0, y0, x1, y1]) => ({ x0, y0, x1, y1, kind: 'low' as const }))
  expect(coverRuns(walls, 1)).toEqual([{ x0: 9.5, x1: 9.5, y0: 3, y1: 5, kind: 'low' }])
})

it('reconstructs merged solid boundaries and leaves the walkable center clear', () => {
  const spec = extractProceduralMapSpec({
    dimensions: { width: 400, height: 400, offset_x: 10, offset_y: 20 },
    flags: { diceframe: { procedural_battlemap: {} } },
    placeables: { walls: Object.fromEntries([110, 310].map(x => [x, {
      endpoints: { x0: x, x1: x, y0: 120, y1: 320 },
    }])) },
  })!
  const cells = solidCells(spec)
  expect(cells).toHaveLength(12)
  expect(cells).not.toContainEqual([1, 2])
  expect(cells).toContainEqual([3, 2])
})

it('keeps noise and genre selection independent of locale', () => {
  expect(noiseField(42)(2.1, 4.5)).toBe(noiseField(42)(2.1, 4.5))
  expect(noiseField(42)(2.1, 4.5)).not.toBe(noiseField(12)(2.1, 4.5))
  expect(['', 'freeform_scifi', 'freeform_wuxia', 'freeform_coc'].map(battlemapGenre))
    .toEqual(['fantasy', 'cyberpunk', 'wuxia', 'noir'])
})

