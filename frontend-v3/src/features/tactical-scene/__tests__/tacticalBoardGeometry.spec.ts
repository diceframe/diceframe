import { describe, expect, it } from 'vitest'
import type { TacticalSceneProjection } from '@/api/types'
import {
  boardLightsOf,
  boardTokensOf,
  boardWallsOf,
  cellSizeOf,
  colLetter,
  coordHeadersOf,
  darknessOpacityOf,
  fitViewOf,
  gridLinesOf,
  gridSummaryOf,
  hoverCoordOf,
  rulerTextOf,
  sceneRectOf,
  snapTokenPosition,
} from '../tacticalBoardGeometry'

function makeScene(overrides: Partial<TacticalSceneProjection> = {}): TacticalSceneProjection {
  return {
    canonical_id: 'sc-1',
    dimensions: { width: 400, height: 400, padding: 0, offset_x: 0, offset_y: 0 },
    grid: { type: 'square', size: 100, distance: 5, units: 'ft' },
    environment: { darkness: 0.5, global_illumination: false },
    placeables: { tokens: {} },
    ...overrides,
  }
}

describe('tacticalBoardGeometry', () => {
  it('computes scene rect, cell size, grid summary and fit view', () => {
    const scene = makeScene({ dimensions: { width: 400, height: 400, padding: 0.5, offset_x: 100, offset_y: 100 } })
    expect(sceneRectOf(scene)).toEqual({ x: -100, y: -100, width: 800, height: 800 })
    expect(sceneRectOf(null)).toEqual({ x: 0, y: 0, width: 1200, height: 800 })
    expect(cellSizeOf(scene)).toBe(100)
    expect(gridSummaryOf(makeScene(), 100)).toBe('4×4 · 5 ft')
    expect(fitViewOf({ x: 0, y: 0, width: 1000, height: 500 }, 500, 500)).toEqual({ zoom: 0.4716981132075472, cx: 500, cy: 250 })
  })

  it('falls back to grid defaults when grid size is missing', () => {
    const scene = makeScene({ grid: { type: 'gridless', size: 0, distance: 0, units: '' } })
    expect(cellSizeOf(scene)).toBe(100)
    expect(gridSummaryOf(scene, 100)).toBe('4×4')
  })

  it('builds column labels, grid lines and coordinate headers', () => {
    expect(colLetter(0)).toBe('A')
    expect(colLetter(25)).toBe('Z')
    expect(colLetter(26)).toBe('AA')
    const scene = makeScene()
    const rect = sceneRectOf(scene)
    const lines = gridLinesOf(scene, rect, 100)
    expect(lines).toHaveLength(10)
    expect(lines.filter(line => line.major)).toHaveLength(2)
    const headers = coordHeadersOf(scene, 100)
    expect(headers.cols.map(c => c.label)).toEqual(['A', 'B', 'C', 'D'])
    expect(headers.rows.map(r => r.label)).toEqual(['1', '2', '3', '4'])
    expect(headers.cols[0].x).toBe(50)
  })

  it('projects tokens with disposition colors, portraits and bar ratios', () => {
    const scene = makeScene({
      placeables: {
        tokens: {
          t1: {
            canonical_id: 't1',
            name: 'Very Long Token Name',
            display: { name: 'Very Long Token Name' },
            position: { x: 50, y: 50 },
            size: { width: 1, height: 1 },
            disposition: 'hostile',
            bars: { hp: { value: 5, max: 10 } },
          },
          t2: {
            canonical_id: 't2',
            display: { name: 'Ally' },
            position: { x: 150, y: 150 },
            size: { width: 1, height: 1 },
            disposition: 'friendly',
          },
          t3: {
            canonical_id: 't3',
            display: { name: 'Hidden' },
            position: { x: 250, y: 250 },
            size: { width: 1, height: 1 },
            hidden: true,
          },
        },
      },
    })
    const tokens = boardTokensOf(scene, 100, { t1: { x: 60, y: 70 } }, { t2: 'blob:t2' })
    expect(tokens.map(t => t.id)).toEqual(['t1', 't2'])
    expect(tokens[0]).toMatchObject({ x: 60, y: 70, rim: '#f87171', fill: '#451a1f', barPct: 0.5, short: 'Very Long T…' })
    expect(tokens[1]).toMatchObject({ rim: '#34d399', fill: '#12352c', portrait: 'blob:t2', barPct: null })
  })

  it('projects walls, lights, darkness and ruler metadata', () => {
    const scene = makeScene({
      placeables: {
        tokens: {},
        walls: {
          w1: { canonical_id: 'w1', endpoints: { x0: 0, y0: 0, x1: 100, y1: 60 }, door: 1, door_state: 1 },
          w2: { canonical_id: 'w2', coords: [10, 20, 30, 40], ds: 2 },
        },
        lights: {
          l1: { canonical_id: 'l1', position: { x: 10, y: 20 }, radius: { dim: 10, bright: 5 }, color: '#fff' },
          l2: { canonical_id: 'l2', position: { x: 30, y: 40 }, radius: 10 },
          l3: { canonical_id: 'l3', hidden: true },
        },
      },
    })
    const walls = boardWallsOf(scene)
    expect(walls[0]).toMatchObject({ mx: 50, my: 30, door: 1, doorState: 1 })
    expect(walls[1]).toMatchObject({ x0: 10, y0: 20, x1: 30, y1: 40, doorState: 2 })
    const lights = boardLightsOf(scene, 100)
    expect(lights).toHaveLength(2)
    expect(lights[0]).toMatchObject({ dimR: 200, brightR: 100, color: '#fff' })
    expect(lights[1]).toMatchObject({ dimR: 200, color: '#f6c471' })
    expect(darknessOpacityOf(scene)).toBeCloseTo(0.39)
    expect(darknessOpacityOf(makeScene({ environment: { darkness: 1, global_illumination: true } }))).toBe(0)
    expect(rulerTextOf({ x0: 0, y0: 0, x1: 300, y1: 0 }, scene, 100)).toBe('15 ft')
    expect(rulerTextOf({ x0: 0, y0: 0, x1: 100, y1: 0 }, makeScene({ grid: { type: 'square', size: 100, distance: 0, units: '' } }), 100)).toBe('1.0 sq')
  })

  it('handles hover coordinates and snapping', () => {
    const scene = makeScene({ dimensions: { width: 400, height: 400, padding: 0, offset_x: 10, offset_y: 20 } })
    expect(hoverCoordOf({ x: 160, y: 220 }, scene, 100)).toBe('B3')
    expect(hoverCoordOf({ x: 0, y: 0 }, scene, 100)).toBe('')
    expect(snapTokenPosition({ x: 260, y: 140 }, scene, 100)).toEqual({ x: 310, y: 120 })
  })
})
