export type ProceduralMapTheme = 'cave' | 'interior' | 'forest' | 'swamp' | 'riverside' | 'field'
export type ProceduralMapGenre = 'fantasy' | 'noir' | 'wuxia' | 'cyberpunk'

export interface ProceduralWallSegment {
  x0: number
  y0: number
  x1: number
  y1: number
  kind: 'solid' | 'low' | 'door'
}

export interface ProceduralLightSource {
  x: number
  y: number
  color: string
  radiusDim: number
  radiusBright: number
}

export type CellCoord = readonly [number, number]

export interface ProceduralThemePalette {
  baseA: string
  baseB: string
  patchA: string
  patchB: string
  speckLight: string
  speckDark: string
  wallOuter: string
  wallFill: string
  wallTop: string
  pathColor: string
  waterRim: string
  waterDeep: string
  waterShallow: string
  waterFoam: string
  grassA: string
  grassB: string
  stoneA: string
  stoneB: string
  gridLine: string
}

export interface ProceduralMapSpec {
  sceneId: string
  theme: ProceduralMapTheme
  genre?: ProceduralMapGenre
  seed: number
  night: boolean
  width: number
  height: number
  offsetX: number
  offsetY: number
  gridSize: number
  cols: number
  rows: number
  walls: ProceduralWallSegment[]
  lights: ProceduralLightSource[]
  difficultCells: CellCoord[]
  deepWaterCells: CellCoord[]
}

export const THEME_PALETTES: Record<ProceduralMapTheme, ProceduralThemePalette> = {
  cave: {
    baseA: '#4b433b', baseB: '#3d3732', patchA: '#5b5248', patchB: '#2f2b27',
    speckLight: 'rgba(196, 180, 158, 0.14)', speckDark: 'rgba(18, 15, 13, 0.28)',
    wallOuter: '#171412', wallFill: '#292420', wallTop: '#5e5449', pathColor: '#5c5247',
    waterRim: '#2d2924', waterDeep: '#1d3238', waterShallow: '#395a63',
    waterFoam: 'rgba(180, 212, 220, 0.35)',
    grassA: '#4b593c', grassB: '#39462d', stoneA: '#6c6358', stoneB: '#4a433c',
    gridLine: 'rgba(20, 16, 12, 0.16)',
  },
  interior: {
    baseA: '#7a6e5d', baseB: '#6d6253', patchA: '#8b7e6b', patchB: '#5d5346',
    speckLight: 'rgba(240, 228, 206, 0.16)', speckDark: 'rgba(30, 24, 18, 0.22)',
    wallOuter: '#1e1915', wallFill: '#3b332c', wallTop: '#6b5e50', pathColor: '#8d7f6a',
    waterRim: '#4a4036', waterDeep: '#2e515c', waterShallow: '#58828d',
    waterFoam: 'rgba(220, 236, 240, 0.42)',
    grassA: '#697848', grassB: '#536138', stoneA: '#8c806f', stoneB: '#574e43',
    gridLine: 'rgba(28, 22, 16, 0.12)',
  },
  forest: {
    baseA: '#5b6f41', baseB: '#4d5f37', patchA: '#71844e', patchB: '#3f4f2d',
    speckLight: 'rgba(206, 218, 152, 0.16)', speckDark: 'rgba(22, 30, 14, 0.26)',
    wallOuter: '#1b2615', wallFill: '#2f4524', wallTop: '#56783d', pathColor: '#a28a63',
    waterRim: '#4a4632', waterDeep: '#23474a', waterShallow: '#487678',
    waterFoam: 'rgba(210, 232, 228, 0.40)',
    grassA: '#758c4d', grassB: '#475e2e', stoneA: '#7c7669', stoneB: '#595348',
    gridLine: 'rgba(20, 28, 14, 0.11)',
  },
  swamp: {
    baseA: '#504e38', baseB: '#434230', patchA: '#625f43', patchB: '#343626',
    speckLight: 'rgba(182, 178, 128, 0.13)', speckDark: 'rgba(16, 18, 12, 0.30)',
    wallOuter: '#1c1d14', wallFill: '#333626', wallTop: '#555840', pathColor: '#696045',
    waterRim: '#332f22', waterDeep: '#1b3130', waterShallow: '#385752',
    waterFoam: 'rgba(176, 204, 194, 0.30)',
    grassA: '#596b38', grassB: '#3f4c26', stoneA: '#686557', stoneB: '#47453b',
    gridLine: 'rgba(16, 18, 12, 0.14)',
  },
  riverside: {
    baseA: '#b29b79', baseB: '#9e8766', patchA: '#768652', patchB: '#c2ae8c',
    speckLight: 'rgba(250, 240, 218, 0.22)', speckDark: 'rgba(56, 44, 28, 0.20)',
    wallOuter: '#2d261e', wallFill: '#544a3d', wallTop: '#877965', pathColor: '#c9b491',
    waterRim: '#6d5e49', waterDeep: '#4a7f8a', waterShallow: '#79afb6',
    waterFoam: 'rgba(232, 246, 248, 0.56)',
    grassA: '#73854d', grassB: '#566737', stoneA: '#9a9488', stoneB: '#6d675c',
    gridLine: 'rgba(46, 36, 24, 0.10)',
  },
  field: {
    baseA: '#b59d7a', baseB: '#a58d6b', patchA: '#7a8a54', patchB: '#c6b08e',
    speckLight: 'rgba(252, 242, 218, 0.22)', speckDark: 'rgba(58, 44, 26, 0.20)',
    wallOuter: '#2d251d', wallFill: '#574b3d', wallTop: '#8d7d67', pathColor: '#ceb996',
    waterRim: '#6c5d47', waterDeep: '#447984', waterShallow: '#74a8b0',
    waterFoam: 'rgba(230, 244, 246, 0.50)',
    grassA: '#76874d', grassB: '#576838', stoneA: '#9b9182', stoneB: '#6d6558',
    gridLine: 'rgba(46, 36, 22, 0.10)',
  },
}

const VALID_THEMES = new Set<ProceduralMapTheme>([
  'cave',
  'interior',
  'forest',
  'swamp',
  'riverside',
  'field',
])

const VALID_GENRES = new Set<ProceduralMapGenre>([
  'fantasy',
  'noir',
  'wuxia',
  'cyberpunk',
])

/** Deterministic 32-bit unsigned PRNG matching backend `mulberry32`. */
export function mulberry32(seed: number): () => number {
  let state = seed >>> 0
  return () => {
    state = (state + 0x6d2b79f5) >>> 0
    let t = Math.imul(state ^ (state >>> 15), 1 | state)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function asRecord(val: unknown): Record<string, unknown> | null {
  return val && typeof val === 'object' && !Array.isArray(val)
    ? (val as Record<string, unknown>)
    : null
}

function parseCellList(raw: unknown): CellCoord[] {
  if (!Array.isArray(raw)) return []
  const out: CellCoord[] = []
  for (const item of raw) {
    if (
      Array.isArray(item)
      && item.length >= 2
      && typeof item[0] === 'number'
      && typeof item[1] === 'number'
      && Number.isFinite(item[0])
      && Number.isFinite(item[1])
    ) {
      out.push([Math.round(item[0]), Math.round(item[1])])
    }
  }
  return out
}

function parseWalls(rawWalls: unknown): ProceduralWallSegment[] {
  const map = asRecord(rawWalls)
  if (!map) return []
  const out: ProceduralWallSegment[] = []
  for (const entry of Object.values(map)) {
    const wall = asRecord(entry)
    if (!wall) continue
    const ep = asRecord(wall.endpoints)
    if (!ep) continue
    const x0 = Number(ep.x0)
    const y0 = Number(ep.y0)
    const x1 = Number(ep.x1)
    const y1 = Number(ep.y1)
    if (![x0, y0, x1, y1].every(Number.isFinite)) continue
    const door = Number(wall.door ?? 0)
    const restrictions = asRecord(wall.restrictions)
    const sight = Number(restrictions?.sight ?? 20)
    const move = Number(restrictions?.move ?? 20)
    let kind: ProceduralWallSegment['kind'] = 'solid'
    if (door > 0) kind = 'door'
    else if (sight === 0 && move > 0) kind = 'low'
    out.push({ x0, y0, x1, y1, kind })
  }
  return out
}

function parseLights(rawLights: unknown): ProceduralLightSource[] {
  const map = asRecord(rawLights)
  if (!map) return []
  const out: ProceduralLightSource[] = []
  for (const entry of Object.values(map)) {
    const light = asRecord(entry)
    if (!light || light.hidden === true) continue
    const pos = asRecord(light.position)
    if (!pos) continue
    const x = Number(pos.x)
    const y = Number(pos.y)
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue
    const radius = asRecord(light.radius)
    out.push({
      x,
      y,
      color: typeof light.color === 'string' && light.color ? light.color : '#ffb866',
      radiusDim: Number(radius?.dim ?? 30) || 30,
      radiusBright: Number(radius?.bright ?? 15) || 15,
    })
  }
  return out
}

/**
 * Extract a procedural battlemap spec from a tactical scene projection.
 * Returns `null` for non-procedural scenes (uploaded art, AI backdrops, presets)
 * so callers never accidentally overwrite real artwork.
 */
export function extractProceduralMapSpec(scene: unknown): ProceduralMapSpec | null {
  const doc = asRecord(scene)
  if (!doc) return null
  const flags = asRecord(doc.flags)
  const df = asRecord(flags?.diceframe)
  const seatVisual = asRecord(doc.procedural_visual)
  const meta = asRecord(df?.procedural_battlemap) || seatVisual
  if (!meta) return null

  const rawTheme = String(meta.theme ?? '').trim().toLowerCase()
  const theme: ProceduralMapTheme = VALID_THEMES.has(rawTheme as ProceduralMapTheme)
    ? (rawTheme as ProceduralMapTheme)
    : 'field'
  const rawGenre = String(meta.genre ?? '').trim().toLowerCase()
  const genre: ProceduralMapGenre | undefined = VALID_GENRES.has(rawGenre as ProceduralMapGenre)
    ? (rawGenre as ProceduralMapGenre)
    : undefined

  const dims = asRecord(doc.dimensions)
  const grid = asRecord(doc.grid)
  const width = Number(dims?.width ?? 0)
  const height = Number(dims?.height ?? 0)
  const gridSize = Math.max(1, Number(grid?.size ?? 100) || 100)
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    return null
  }

  const terrain = asRecord(df?.board_terrain) || seatVisual
  const placeables = asRecord(doc.placeables)
  const seedRaw = Number(meta.seed ?? 0)
  const seed = Number.isFinite(seedRaw) ? seedRaw >>> 0 : 0

  return {
    sceneId: String(doc.canonical_id ?? ''),
    theme,
    ...(genre ? { genre } : {}),
    seed,
    night: meta.night === true,
    width,
    height,
    offsetX: Number(dims?.offset_x ?? 0) || 0,
    offsetY: Number(dims?.offset_y ?? 0) || 0,
    gridSize,
    cols: Math.max(1, Math.round(width / gridSize)),
    rows: Math.max(1, Math.round(height / gridSize)),
    walls: parseWalls(placeables?.walls),
    lights: parseLights(placeables?.lights),
    difficultCells: parseCellList(terrain?.difficult),
    deepWaterCells: parseCellList(terrain?.deep_water),
  }
}

export function buildProceduralMapCacheKey(spec: ProceduralMapSpec): string {
  return JSON.stringify(spec)
}
