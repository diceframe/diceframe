import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  buildProceduralMapCacheKey,
  clearProceduralMapCache,
  extractProceduralMapSpec,
  mulberry32,
  renderProceduralBattlemapUrl,
  type ProceduralMapTheme,
} from '../proceduralMapRenderer'

function makeProceduralScene(
  theme: ProceduralMapTheme,
  overrides: Record<string, unknown> = {},
) {
  return {
    canonical_id: `scene.proc.${theme}`,
    display_name: `Test ${theme}`,
    background: null,
    dimensions: { width: 1800, height: 1300, padding: 0, offset_x: 0, offset_y: 0 },
    grid: { type: 'square', size: 100, distance: 5, units: 'ft' },
    placeables: {
      tokens: {},
      walls: {
        'wall.s.0001': {
          canonical_id: 'wall.s.0001',
          endpoints: { x0: 100, y0: 100, x1: 1700, y1: 100 },
          door: 0,
          restrictions: { move: 20, sight: 20, sound: 20, light: 20 },
        },
        'wall.s.0002': {
          canonical_id: 'wall.s.0002',
          endpoints: { x0: 500, y0: 400, x1: 700, y1: 400 },
          door: 0,
          restrictions: { move: 20, sight: 20, sound: 20, light: 20 },
        },
        'wall.l.0001': {
          canonical_id: 'wall.l.0001',
          endpoints: { x0: 300, y0: 600, x1: 800, y1: 600 },
          door: 0,
          restrictions: { move: 20, sight: 0, sound: 20, light: 0 },
        },
        'wall.d.0001': {
          canonical_id: 'wall.d.0001',
          endpoints: { x0: 800, y0: 600, x1: 800, y1: 700 },
          door: 1,
          door_state: 0,
          restrictions: { move: 20, sight: 20, sound: 20, light: 20 },
        },
      },
      lights: {
        'light.p.0001': {
          canonical_id: 'light.p.0001',
          position: { x: 650, y: 550 },
          radius: { bright: 20, dim: 40 },
          color: '#ffbe73',
          hidden: false,
        },
        'light.p.hidden': {
          canonical_id: 'light.p.hidden',
          position: { x: 250, y: 250 },
          radius: { bright: 10, dim: 20 },
          color: '#ffffff',
          hidden: true,
        },
      },
    },
    flags: {
      diceframe: {
        procedural_battlemap: {
          version: 1,
          theme,
          seed: 123456,
          width: 18,
          height: 13,
          night: false,
        },
        board_terrain: {
          difficult: [[4, 5], [5, 5], [9, 6]],
          deep_water: [[8, 2], [8, 3], [8, 4], [9, 4]],
        },
      },
    },
    ...overrides,
  }
}

function createMockCanvas2d() {
  const ops: string[] = []
  const makeGradient = () => ({ addColorStop: vi.fn() })
  const ctx: Record<string, unknown> = {
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
    lineCap: 'butt',
    lineJoin: 'miter',
    globalAlpha: 1,
    globalCompositeOperation: 'source-over',
    save: vi.fn(() => ops.push('save')),
    restore: vi.fn(() => ops.push('restore')),
    beginPath: vi.fn(() => ops.push('beginPath')),
    closePath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    quadraticCurveTo: vi.fn(),
    arc: vi.fn(() => ops.push('arc')),
    ellipse: vi.fn(() => ops.push('ellipse')),
    fill: vi.fn(() => ops.push('fill')),
    stroke: vi.fn(() => ops.push('stroke')),
    fillRect: vi.fn(() => ops.push('fillRect')),
    strokeRect: vi.fn(() => ops.push('strokeRect')),
    createLinearGradient: vi.fn(makeGradient),
    createRadialGradient: vi.fn(makeGradient),
  }
  return { ctx: ctx as unknown as CanvasRenderingContext2D, ops }
}

function mockDocumentCanvas(options: { webp?: string; png?: string; nullCtx?: boolean } = {}) {
  const createCount = { value: 0 }
  const lastOps: string[] = []
  const origCreate = document.createElement.bind(document)
  const spy = vi.spyOn(document, 'createElement').mockImplementation((tagName: string) => {
    if (tagName.toLowerCase() === 'canvas') {
      createCount.value += 1
      const { ctx, ops } = createMockCanvas2d()
      const fakeCanvas = {
        width: 0,
        height: 0,
        getContext: vi.fn((type: string) => {
          if (type !== '2d' || options.nullCtx) return null
          return ctx
        }),
        toDataURL: vi.fn((mime?: string) => {
          lastOps.length = 0
          lastOps.push(...ops)
          if (mime === 'image/png') return options.png ?? 'data:image/png;base64,PNGDATA'
          return options.webp ?? 'data:image/webp;base64,WEBPDATA'
        }),
      }
      return fakeCanvas as unknown as HTMLCanvasElement
    }
    return origCreate(tagName)
  })
  return { spy, createCount, lastOps }
}

afterEach(() => {
  vi.restoreAllMocks()
  clearProceduralMapCache()
})

describe('proceduralMapRenderer', () => {
  it('returns null for non-procedural or invalid scenes', () => {
    expect(extractProceduralMapSpec(null)).toBeNull()
    expect(extractProceduralMapSpec({})).toBeNull()
    expect(extractProceduralMapSpec({
      canonical_id: 'uploaded',
      dimensions: { width: 1000, height: 800 },
      grid: { size: 100 },
      background: { asset_id: 'abc' },
      flags: {},
    })).toBeNull()
    expect(extractProceduralMapSpec(makeProceduralScene('cave', {
      dimensions: { width: 0, height: 1300 },
    }))).toBeNull()
  })

  it('extracts walls, lights, terrain cells, and night flag accurately', () => {
    const scene = makeProceduralScene('riverside')
    const spec = extractProceduralMapSpec(scene)
    expect(spec).not.toBeNull()
    expect(spec!.theme).toBe('riverside')
    expect(spec!.seed).toBe(123456)
    expect(spec!.cols).toBe(18)
    expect(spec!.rows).toBe(13)
    expect(spec!.walls.map(w => w.kind)).toEqual(['solid', 'solid', 'low', 'door'])
    expect(spec!.lights).toHaveLength(1)
    expect(spec!.difficultCells).toHaveLength(3)
    expect(spec!.deepWaterCells).toHaveLength(4)
  })

  it('falls back unknown theme names to field', () => {
    const scene = makeProceduralScene('field')
    ;(scene.flags.diceframe.procedural_battlemap as Record<string, unknown>).theme = 'mystery_void'
    const spec = extractProceduralMapSpec(scene)
    expect(spec!.theme).toBe('field')
  })

  it('mulberry32 is strictly deterministic for identical seeds', () => {
    const a = mulberry32(42)
    const b = mulberry32(42)
    const seqA = Array.from({ length: 6 }, () => a())
    const seqB = Array.from({ length: 6 }, () => b())
    expect(seqA).toEqual(seqB)
  })

  it('safely returns empty string when Canvas 2D context is unavailable', () => {
    mockDocumentCanvas({ nullCtx: true })
    expect(renderProceduralBattlemapUrl(makeProceduralScene('cave'))).toBe('')
  })

  it('returns empty string for non-procedural scenes without touching canvas', () => {
    const { createCount } = mockDocumentCanvas()
    expect(renderProceduralBattlemapUrl({ canonical_id: 'normal', dimensions: { width: 1000, height: 800 } })).toBe('')
    expect(createCount.value).toBe(0)
  })

  it('renders all 6 themes and night mode with rich Canvas draw calls', () => {
    const { createCount, lastOps } = mockDocumentCanvas()
    const themes: ProceduralMapTheme[] = ['cave', 'interior', 'forest', 'swamp', 'riverside', 'field']
    for (const theme of themes) {
      const url = renderProceduralBattlemapUrl(makeProceduralScene(theme))
      expect(url).toBe('data:image/webp;base64,WEBPDATA')
      expect(lastOps.length).toBeGreaterThan(100)
    }

    const nightScene = makeProceduralScene('forest')
    ;(nightScene.flags.diceframe.procedural_battlemap as Record<string, unknown>).night = true
    expect(renderProceduralBattlemapUrl(nightScene)).toBe('data:image/webp;base64,WEBPDATA')
    expect(createCount.value).toBe(7)
  })

  it('falls back to PNG when WebP dataURL is unsupported', () => {
    mockDocumentCanvas({ webp: 'data:text/plain;base64,BAD', png: 'data:image/png;base64,OK' })
    expect(renderProceduralBattlemapUrl(makeProceduralScene('interior'))).toBe('data:image/png;base64,OK')
  })

  it('caches rendered URLs and invalidates when cache key fields change', () => {
    const { createCount } = mockDocumentCanvas()
    const sceneA = makeProceduralScene('field')
    const url1 = renderProceduralBattlemapUrl(sceneA)
    const url2 = renderProceduralBattlemapUrl(sceneA)
    expect(url1).toBe(url2)
    expect(createCount.value).toBe(1)

    const sceneB = makeProceduralScene('field')
    ;(sceneB.flags.diceframe.procedural_battlemap as Record<string, unknown>).seed = 999
    renderProceduralBattlemapUrl(sceneB)
    expect(createCount.value).toBe(2)

    const specA = extractProceduralMapSpec(sceneA)!
    const specB = extractProceduralMapSpec(sceneB)!
    expect(buildProceduralMapCacheKey(specA)).not.toBe(buildProceduralMapCacheKey(specB))
  })
})
