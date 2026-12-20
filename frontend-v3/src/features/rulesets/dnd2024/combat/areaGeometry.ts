import type { BattleToken } from './battleView'

/** A point on the board in cells: `.0` is an intersection, `.5` a cell centre. */
export interface GridPoint {
  x: number
  y: number
}

export type AreaOverlay =
  | { kind: 'circle'; cx: number; cy: number; r: number }
  | { kind: 'rect'; x: number; y: number; w: number; h: number }
  | { kind: 'polygon'; points: GridPoint[] }

export interface AreaAim {
  /** Degrees, 0 = +x; y grows downward, the same axes the engine measures in. */
  degrees: number | null
  /** `face` = the cube opens from the caster instead of being centred on it. */
  originMode?: string
  /** A line is a strip, so its two sizes travel separately. */
  lengthFt?: number
  widthFt?: number
}

/** 2024: a cone's width at any distance equals that distance, so half = atan(.5). */
const CONE_HALF_ANGLE = Math.atan(0.5)

/** Shapes whose template does not turn: the origin is its centre. */
export const UNTURNED_AREA_SHAPES = new Set(['sphere', 'cylinder', 'emanation', 'cube'])

/** A token's footprint centre in cells (`.5` for a 1x1); `null` in theater. */
export function tokenAnchor(token: BattleToken | null): GridPoint | null {
  const coord = token?.coord
  if (!coord || typeof coord.y !== 'number') return null
  if (typeof coord.x !== 'number') return null
  const w = token?.footprint?.w ?? 1
  const h = token?.footprint?.h ?? 1
  return { x: coord.x + w / 2, y: coord.y + h / 2 }
}

/** What the board needs to draw and keep drawing a pending placement. */
export interface PlacementState {
  /** The next click picks the point. */
  armed: boolean
  /** The point already picked, in cells; the template stays up after the picker closes. */
  origin: GridPoint | null
  overlay: AreaOverlay | null
}

/** Cone triangle / line strip / face cube — same geometry as the engine's. */
function turnedOverlay(
  shape: string, sizeFt: number, origin: GridPoint, cell: number, aim: AreaAim,
): AreaOverlay | null {
  if (aim.degrees === null) return null
  const degrees = Number(aim.degrees)
  if (!Number.isFinite(degrees)) return null
  const rad = (degrees * Math.PI) / 180
  const ux = Math.cos(rad)
  const uy = Math.sin(rad)
  const nx = -uy
  const ny = ux
  const size = Number(sizeFt)
  if (shape === 'cube' && aim.originMode === 'face') {
    if (!Number.isFinite(size) || size <= 0) return null
    const len = size / cell
    const half = size / 2 / cell
    const farX = origin.x + len * ux
    const farY = origin.y + len * uy
    return {
      kind: 'polygon',
      points: [
        { x: origin.x - half * nx, y: origin.y - half * ny },
        { x: farX - half * nx, y: farY - half * ny },
        { x: farX + half * nx, y: farY + half * ny },
        { x: origin.x + half * nx, y: origin.y + half * ny },
      ],
    }
  }
  if (shape === 'cone') {
    if (!Number.isFinite(size) || size <= 0) return null
    const len = size / cell
    return {
      kind: 'polygon',
      points: [
        origin,
        {
          x: origin.x + len * Math.cos(rad - CONE_HALF_ANGLE),
          y: origin.y + len * Math.sin(rad - CONE_HALF_ANGLE),
        },
        {
          x: origin.x + len * Math.cos(rad + CONE_HALF_ANGLE),
          y: origin.y + len * Math.sin(rad + CONE_HALF_ANGLE),
        },
      ],
    }
  }
  if (shape === 'line') {
    const length = Number(aim.lengthFt)
    const width = Number(aim.widthFt)
    if (!Number.isFinite(length) || length <= 0) return null
    if (!Number.isFinite(width) || width <= 0) return null
    const len = length / cell
    const half = width / 2 / cell
    const farX = origin.x + len * ux
    const farY = origin.y + len * uy
    return {
      kind: 'polygon',
      points: [
        { x: origin.x - half * nx, y: origin.y - half * ny },
        { x: farX - half * nx, y: farY - half * ny },
        { x: farX + half * nx, y: farY + half * ny },
        { x: origin.x + half * nx, y: origin.y + half * ny },
      ],
    }
  }
  return null
}

/** The template for one cast, or null when it cannot be drawn. */
export function areaOverlay(
  shape: string, sizeFt: number, origin: GridPoint, cellSize: number,
  aim?: AreaAim | null,
): AreaOverlay | null {
  const cell = Math.max(1, Number(cellSize) || 5)
  if (aim) return turnedOverlay(shape, sizeFt, origin, cell, aim)
  if (!UNTURNED_AREA_SHAPES.has(shape)) return null
  const size = Number(sizeFt)
  if (!Number.isFinite(size) || size <= 0) return null
  const span = size / cell
  if (shape === 'cube') {
    return { kind: 'rect', x: origin.x - span / 2, y: origin.y - span / 2, w: span, h: span }
  }
  return { kind: 'circle', cx: origin.x, cy: origin.y, r: span }
}

/**
 * The eight points a cone or line may open from, in engine order:
 * N, W, E, S edge midpoints, then NW, NE, SW, SE corners.
 */
export function footprintApexes(token: BattleToken | null): GridPoint[] {
  const coord = token?.coord
  if (!coord || typeof coord.x !== 'number' || typeof coord.y !== 'number') return []
  const x = coord.x
  const y = coord.y
  const w = Math.max(1, Number(token?.footprint?.w) || 1)
  const h = Math.max(1, Number(token?.footprint?.h) || 1)
  return [
    { x: x + w / 2, y },
    { x, y: y + h / 2 },
    { x: x + w, y: y + h / 2 },
    { x: x + w / 2, y: y + h },
    { x, y },
    { x: x + w, y },
    { x, y: y + h },
    { x: x + w, y: y + h },
  ]
}

function polygonArea(points: GridPoint[]): number {
  let sum = 0
  for (let index = 0; index < points.length; index += 1) {
    const a = points[index]!
    const b = points[(index + 1) % points.length]!
    sum += a.x * b.y - b.x * a.y
  }
  return Math.abs(sum) / 2
}

function clipSide(points: GridPoint[], side: (p: GridPoint) => number): GridPoint[] {
  const kept: GridPoint[] = []
  for (let index = 0; index < points.length; index += 1) {
    const a = points[index]!
    const b = points[(index + 1) % points.length]!
    const da = side(a)
    const db = side(b)
    if (da >= 0) kept.push(a)
    if ((da >= 0) !== (db >= 0)) {
      const ratio = da / (da - db)
      kept.push({ x: a.x + (b.x - a.x) * ratio, y: a.y + (b.y - a.y) * ratio })
    }
  }
  return kept
}

function coveredCells(points: GridPoint[], token: BattleToken): number {
  const coord = token.coord
  const y = typeof coord.y === 'number' ? coord.y : 0
  const w = Math.max(1, Number(token.footprint?.w) || 1)
  const h = Math.max(1, Number(token.footprint?.h) || 1)
  let polygon = points
  for (const side of [
    (p: GridPoint) => p.x - coord.x,
    (p: GridPoint) => coord.x + w - p.x,
    (p: GridPoint) => p.y - y,
    (p: GridPoint) => y + h - p.y,
  ]) {
    polygon = clipSide(polygon, side)
    if (!polygon.length) return 0
  }
  return polygonArea(polygon)
}

/**
 * Where the server will open this cone or line from (mirrors `apex.turn_origin`).
 */
export function turnedApex(
  token: BattleToken | null, shape: string, sizeFt: number, cellSize: number, aim: AreaAim,
): GridPoint | null {
  if (aim.originMode === 'face') return tokenAnchor(token)
  const centre = tokenAnchor(token)
  if (!centre || aim.degrees === null) return null
  const cell = Math.max(1, Number(cellSize) || 5)
  const radians = (Number(aim.degrees) * Math.PI) / 180
  if (!Number.isFinite(radians)) return null
  const touching = 1e-6 / (cell * cell)
  const tieEpsilon = 1e-9
  let best: GridPoint | null = null
  let bestDelta = Infinity
  for (const apex of footprintApexes(token)) {
    const overlay = turnedOverlay(shape, sizeFt, apex, cell, aim)
    if (!overlay || overlay.kind !== 'polygon' || !token) continue
    if (coveredCells(overlay.points, token) > touching) continue
    const bearing = Math.atan2(apex.y - centre.y, apex.x - centre.x)
    const delta = Math.abs(Math.atan2(Math.sin(bearing - radians), Math.cos(bearing - radians)))
    if (delta < bestDelta - tieEpsilon) {
      best = apex
      bestDelta = delta
    }
  }
  return best
}
