/**
 * Unified 16:9 full-art world map definitions (WorldX architecture).
 * Each theme renders a single cohesive 1376x768 hand-painted overhead map
 * paired with a fine-grained 86x48 (16px cell) walkable collision grid,
 * interactive hotspots, lantern light anchors, farm plot coordinates,
 * and curated 8-character spawn positions.
 */

export const WORLD_W = 1376
export const WORLD_H = 768
export const NAV_CELL = 16
export const NAV_COLS = WORLD_W / NAV_CELL // 86
export const NAV_ROWS = WORLD_H / NAV_CELL // 48

export interface RectNorm {
  x0: number
  y0: number
  x1: number
  y1: number
}

export interface WorldRegion {
  id: 'farmhouse' | 'farm' | 'bridge' | 'tavern' | 'smithy' | 'plaza' | 'store' | 'mine' | 'river_bank'
  cx: number // normalized 0..1
  cy: number // normalized 0..1
  radius: number // normalized radius for clicking
  action?: 'fishing' | 'mine' | 'farm' | 'market' | 'sleep'
  labelKey: string
}

export interface WorldMapConfig {
  themeId: string
  mapUrl: string
  /** Walkable regions painted as TRUE (union of roads, plazas, courtyards, bridges). */
  walkableRects: RectNorm[]
  /** Solid obstacle footprints carved out as FALSE (buildings, river water, fountain, trees). */
  blockedRects: RectNorm[]
  /** Named regions for autonomous drama staging & hotspot clicks. */
  regions: WorldRegion[]
  /** Exact lantern coordinates on the painted map for dusk/night additive glow. */
  lamps: Array<{ x: number; y: number }>
  /** 3x3 farm crop overlay coordinates mapped onto the painted west-bank farm plots. */
  farmPlotOrigin: { x: number; y: number; stepX: number; stepY: number }
  /** Default player avatar spawn point (normalized 0..1). */
  playerSpawn: { x: number; y: number }
  /** Curated 8-NPC home positions (normalized 0..1) aligned to each character's workplace. */
  npcHomes: Record<string, { x: number; y: number; region: WorldRegion['id'] }>
}

const QINGYUN_MAP: WorldMapConfig = {
  themeId: 'qingyun',
  mapUrl: '/shared-assets/town-assets/worlds/qingyun/background.webp',
  walkableRects: [
    // Full horizontal stone main street + arched wooden bridge across canal
    { x0: 0.01, y0: 0.45, x1: 0.99, y1: 0.55 },
    // West bank farmhouse courtyard gate & garden path
    { x0: 0.13, y0: 0.30, x1: 0.22, y1: 0.46 },
    // West bank farm path & garden lanes
    { x0: 0.04, y0: 0.55, x1: 0.25, y1: 0.94 },
    // East bank Inn / Tavern open patio
    { x0: 0.47, y0: 0.28, x1: 0.65, y1: 0.46 },
    // Open-roofed Swordsmith courtyard interior + archway door
    { x0: 0.69, y0: 0.18, x1: 0.80, y1: 0.35 },
    { x0: 0.72, y0: 0.34, x1: 0.77, y1: 0.46 },
    // Northeast mine rocky trail
    { x0: 0.84, y0: 0.22, x1: 0.96, y1: 0.46 },
    // East vertical side street + southern riverside market promenade
    { x0: 0.53, y0: 0.55, x1: 0.60, y1: 0.89 },
    { x0: 0.56, y0: 0.79, x1: 0.97, y1: 0.90 },
    { x0: 0.82, y0: 0.55, x1: 0.96, y1: 0.81 },
  ],
  blockedRects: [
    // River canal above & below bridge
    { x0: 0.31, y0: 0.0, x1: 0.46, y1: 0.43 },
    { x0: 0.31, y0: 0.55, x1: 0.46, y1: 1.0 },
    { x0: 0.45, y0: 0.84, x1: 0.56, y1: 1.0 },
    // West farmhouse roofs & shed
    { x0: 0.06, y0: 0.10, x1: 0.26, y1: 0.29 },
    { x0: 0.24, y0: 0.56, x1: 0.31, y1: 0.76 },
    // East inn roof
    { x0: 0.47, y0: 0.04, x1: 0.64, y1: 0.27 },
    // South market building roofs
    { x0: 0.46, y0: 0.55, x1: 0.53, y1: 0.78 },
    { x0: 0.60, y0: 0.56, x1: 0.82, y1: 0.78 },
    { x0: 0.83, y0: 0.56, x1: 0.93, y1: 0.72 },
  ],
  regions: [
    { id: 'farmhouse', cx: 0.17, cy: 0.38, radius: 0.07, action: 'sleep', labelKey: 'farmhouse' },
    { id: 'farm', cx: 0.17, cy: 0.73, radius: 0.11, action: 'farm', labelKey: 'farm' },
    { id: 'bridge', cx: 0.38, cy: 0.49, radius: 0.07, labelKey: 'bridge' },
    { id: 'river_bank', cx: 0.38, cy: 0.68, radius: 0.08, action: 'fishing', labelKey: 'river_bank' },
    { id: 'tavern', cx: 0.56, cy: 0.36, radius: 0.09, labelKey: 'tavern' },
    { id: 'smithy', cx: 0.74, cy: 0.28, radius: 0.08, labelKey: 'smithy' },
    { id: 'plaza', cx: 0.64, cy: 0.50, radius: 0.10, labelKey: 'plaza' },
    { id: 'store', cx: 0.74, cy: 0.84, radius: 0.09, action: 'market', labelKey: 'general_store' },
    { id: 'mine', cx: 0.90, cy: 0.28, radius: 0.07, action: 'mine', labelKey: 'mine_entrance' },
  ],
  lamps: [
    { x: 0.05, y: 0.41 },
    { x: 0.29, y: 0.41 },
    { x: 0.29, y: 0.54 },
    { x: 0.48, y: 0.40 },
    { x: 0.48, y: 0.54 },
    { x: 0.52, y: 0.26 },
    { x: 0.63, y: 0.26 },
    { x: 0.86, y: 0.41 },
    { x: 0.95, y: 0.41 },
    { x: 0.61, y: 0.86 },
    { x: 0.82, y: 0.86 },
    { x: 0.95, y: 0.86 },
  ],
  farmPlotOrigin: { x: 0.07, y: 0.66, stepX: 0.04, stepY: 0.07 },
  playerSpawn: { x: 0.24, y: 0.50 },
  npcHomes: {
    'npc-maeve': { x: 0.56, y: 0.36, region: 'tavern' },
    'npc-aelin': { x: 0.74, y: 0.28, region: 'smithy' },
    'npc-raven': { x: 0.67, y: 0.50, region: 'plaza' },
    'npc-toby': { x: 0.50, y: 0.50, region: 'bridge' },
    'npc-bram': { x: 0.72, y: 0.84, region: 'store' },
    'npc-clara': { x: 0.88, y: 0.84, region: 'store' },
    'npc-finn': { x: 0.88, y: 0.38, region: 'mine' },
    'npc-leo': { x: 0.17, y: 0.70, region: 'farm' },
  },
}

const MISTBROOK_MAP: WorldMapConfig = {
  themeId: 'mistbrook',
  mapUrl: '/shared-assets/town-assets/worlds/mistbrook/background.webp',
  walkableRects: [
    // Horizontal main cobbled road + timber river bridge
    { x0: 0.01, y0: 0.46, x1: 0.99, y1: 0.55 },
    // West farmhouse front walk & courtyard
    { x0: 0.14, y0: 0.34, x1: 0.25, y1: 0.46 },
    // West fenced farm garden & lanes
    { x0: 0.11, y0: 0.56, x1: 0.33, y1: 0.87 },
    // East tavern patio & picnic tables
    { x0: 0.50, y0: 0.29, x1: 0.69, y1: 0.45 },
    // Open-air smithy courtyard
    { x0: 0.71, y0: 0.23, x1: 0.86, y1: 0.42 },
    // Northeast mine trail
    { x0: 0.85, y0: 0.21, x1: 0.96, y1: 0.46 },
    // Generous central fountain & lantern-oak cobblestone plaza
    { x0: 0.57, y0: 0.41, x1: 0.86, y1: 0.68 },
    // South market road, stall promenade & footbridge
    { x0: 0.60, y0: 0.68, x1: 0.88, y1: 0.85 },
    { x0: 0.71, y0: 0.84, x1: 0.77, y1: 0.98 },
  ],
  blockedRects: [
    // Curving river above & below main bridge
    { x0: 0.35, y0: 0.0, x1: 0.47, y1: 0.44 },
    { x0: 0.36, y0: 0.56, x1: 0.49, y1: 0.86 },
    { x0: 0.44, y0: 0.78, x1: 0.60, y1: 0.98 },
    { x0: 0.55, y0: 0.87, x1: 0.70, y1: 1.0 },
    { x0: 0.78, y0: 0.87, x1: 1.0, y1: 1.0 },
    // Buildings: farmhouse, tavern, general store
    { x0: 0.09, y0: 0.10, x1: 0.27, y1: 0.33 },
    { x0: 0.49, y0: 0.04, x1: 0.68, y1: 0.28 },
    { x0: 0.87, y0: 0.57, x1: 0.97, y1: 0.81 },
    // Central fountain basin & giant oak trunk (walk cleanly around them!)
    { x0: 0.64, y0: 0.49, x1: 0.69, y1: 0.56 },
    { x0: 0.73, y0: 0.44, x1: 0.80, y1: 0.57 },
  ],
  regions: [
    { id: 'farmhouse', cx: 0.18, cy: 0.38, radius: 0.07, action: 'sleep', labelKey: 'farmhouse' },
    { id: 'farm', cx: 0.22, cy: 0.71, radius: 0.11, action: 'farm', labelKey: 'farm' },
    { id: 'bridge', cx: 0.42, cy: 0.50, radius: 0.07, labelKey: 'bridge' },
    { id: 'river_bank', cx: 0.42, cy: 0.70, radius: 0.08, action: 'fishing', labelKey: 'river_bank' },
    { id: 'tavern', cx: 0.59, cy: 0.35, radius: 0.09, labelKey: 'tavern' },
    { id: 'smithy', cx: 0.78, cy: 0.30, radius: 0.08, labelKey: 'smithy' },
    { id: 'plaza', cx: 0.62, cy: 0.58, radius: 0.11, labelKey: 'plaza' },
    { id: 'store', cx: 0.83, cy: 0.72, radius: 0.09, action: 'market', labelKey: 'general_store' },
    { id: 'mine', cx: 0.91, cy: 0.26, radius: 0.07, action: 'mine', labelKey: 'mine_entrance' },
  ],
  lamps: [
    { x: 0.04, y: 0.41 },
    { x: 0.34, y: 0.42 },
    { x: 0.34, y: 0.54 },
    { x: 0.50, y: 0.42 },
    { x: 0.50, y: 0.54 },
    { x: 0.76, y: 0.46 },
    { x: 0.73, y: 0.50 },
    { x: 0.80, y: 0.50 },
    { x: 0.96, y: 0.42 },
    { x: 0.96, y: 0.54 },
    { x: 0.91, y: 0.19 },
  ],
  farmPlotOrigin: { x: 0.15, y: 0.66, stepX: 0.06, stepY: 0.08 },
  playerSpawn: { x: 0.26, y: 0.50 },
  npcHomes: {
    'npc-maeve': { x: 0.59, y: 0.35, region: 'tavern' },
    'npc-aelin': { x: 0.78, y: 0.30, region: 'smithy' },
    'npc-raven': { x: 0.62, y: 0.60, region: 'plaza' },
    'npc-toby': { x: 0.53, y: 0.50, region: 'bridge' },
    'npc-bram': { x: 0.82, y: 0.72, region: 'store' },
    'npc-clara': { x: 0.72, y: 0.76, region: 'store' },
    'npc-finn': { x: 0.89, y: 0.36, region: 'mine' },
    'npc-leo': { x: 0.22, y: 0.68, region: 'farm' },
  },
}

export function getWorldMapConfig(themeId: string): WorldMapConfig {
  return themeId === 'qingyun' ? QINGYUN_MAP : MISTBROOK_MAP
}

/** Build the 86x48 boolean walkable grid (row-major: grid[r * NAV_COLS + c]). */
export function buildWalkableGrid(config: WorldMapConfig): Uint8Array {
  const grid = new Uint8Array(NAV_COLS * NAV_ROWS)
  const fillRect = (r: RectNorm, val: number) => {
    const c0 = Math.max(0, Math.floor(r.x0 * NAV_COLS))
    const c1 = Math.min(NAV_COLS - 1, Math.ceil(r.x1 * NAV_COLS))
    const r0 = Math.max(0, Math.floor(r.y0 * NAV_ROWS))
    const r1 = Math.min(NAV_ROWS - 1, Math.ceil(r.y1 * NAV_ROWS))
    for (let row = r0; row <= r1; row++) {
      for (let col = c0; col <= c1; col++) {
        grid[row * NAV_COLS + col] = val
      }
    }
  }
  for (const rect of config.walkableRects) fillRect(rect, 1)
  for (const rect of config.blockedRects) fillRect(rect, 0)
  return grid
}

export function normToWorld(nx: number, ny: number): { x: number; y: number } {
  return { x: Math.round(nx * WORLD_W), y: Math.round(ny * WORLD_H) }
}

export function worldToNavCell(x: number, y: number): { col: number; row: number } {
  return {
    col: Math.max(0, Math.min(NAV_COLS - 1, Math.floor(x / NAV_CELL))),
    row: Math.max(0, Math.min(NAV_ROWS - 1, Math.floor(y / NAV_CELL))),
  }
}

export function navCellToWorld(col: number, row: number): { x: number; y: number } {
  return {
    x: col * NAV_CELL + NAV_CELL * 0.5,
    y: row * NAV_CELL + NAV_CELL * 0.5,
  }
}

export function getRegionAnchor(config: WorldMapConfig, regionId: string): { x: number; y: number } {
  const found = config.regions.find((r) => r.id === regionId) ?? config.regions.find((r) => r.id === 'plaza')!
  return normToWorld(found.cx, found.cy)
}

export function getNpcHomeWorld(config: WorldMapConfig, npcId: string, index = 0): { x: number; y: number } {
  const home = config.npcHomes[npcId]
  if (home) return normToWorld(home.x, home.y)
  // Fallback for imported DF characters: place cleanly around central plaza
  const plaza = config.regions.find((r) => r.id === 'plaza') ?? config.regions[0]
  const angle = (index * 1.15) % (Math.PI * 2)
  return normToWorld(plaza.cx + Math.cos(angle) * 0.06, plaza.cy + Math.sin(angle) * 0.05)
}
