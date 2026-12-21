import type { CharacterPortrait } from '@/api/types'
import type { RulesetCombatActor, RulesetGridBoard, RulesetGridWall } from './types'

export {
  areaOverlay,
  footprintApexes,
  tokenAnchor,
  turnedApex,
  UNTURNED_AREA_SHAPES,
  type AreaAim,
  type AreaOverlay,
  type GridPoint,
  type PlacementState,
} from './areaGeometry'

export interface BattleCoord {
  x: number
  y?: number
}

export type BattleSide = 'ally' | 'enemy'

export interface BattleToken {
  id: string
  name: string
  side: BattleSide
  hp: number
  maxHp: number
  hpRatio: number
  tempHp: number
  armorClass?: number
  conditions: string[]
  coord: BattleCoord
  isCurrent: boolean
  isDefeated: boolean
  isDying: boolean
  isOwn: boolean
  footprint?: { w: number; h: number }
  zoneIds: string[]
  /** Roster portrait from the character sheet; display only. */
  portrait?: CharacterPortrait | null
}

export type BattlefieldLayoutKind = 'line' | 'grid' | 'list'

const LAYOUT_BY_POSITION_MODE: Record<string, BattlefieldLayoutKind> = {
  theater: 'line',
  grid: 'grid',
}

export function battlefieldLayoutFor(positionMode: string | undefined): BattlefieldLayoutKind {
  return LAYOUT_BY_POSITION_MODE[String(positionMode || 'theater')] ?? 'list'
}

export function buildBattleTokens(
  actors: RulesetCombatActor[],
  currentActorId: string,
  ownActorId: string,
  portraitFor?: (actor: RulesetCombatActor) => CharacterPortrait | null,
): BattleToken[] {
  return actors.map((actor) => {
    const maxHp = Math.max(1, Number(actor.max_hp) || 1)
    const hp = Number(actor.hp) || 0
    const dead = Boolean(actor.conditions?.dead || actor.is_dead)
    const down = hp <= 0 && actor.kind !== 'enemy' && !dead
    const spatial = actor.spatial_position
    const coord: BattleCoord = spatial
      ? { x: Number(spatial.x) || 0, y: Number(spatial.y) || 0 }
      : { x: Number(actor.position || 0) }
    const footprint = spatial?.footprint
      ? { w: Math.max(1, Number(spatial.footprint.w) || 1), h: Math.max(1, Number(spatial.footprint.h) || 1) }
      : undefined
    return {
      id: actor.actor_id,
      name: actor.name || actor.actor_id,
      side: actor.kind === 'enemy' ? 'enemy' : 'ally',
      hp,
      maxHp: Number(actor.max_hp) || 0,
      hpRatio: Math.max(0, Math.min(1, hp / maxHp)),
      tempHp: Number(actor.temp_hp) || 0,
      armorClass: actor.armor_class ?? actor.ac,
      conditions: Object.keys(actor.conditions || {}),
      coord,
      footprint,
      zoneIds: Array.isArray(actor.zones) ? actor.zones.map(String) : [],
      portrait: portraitFor ? portraitFor(actor) : null,
      isCurrent: actor.actor_id === currentActorId,
      isDefeated: dead || (hp <= 0 && !down),
      isDying: down,
      isOwn: actor.actor_id === `player:${ownActorId}` || actor.actor_id === ownActorId,
    }
  })
}

/** Distance in feet between two coordinates (Chebyshev on grid, 1D in theater). */
export function battleDistance(from: BattleCoord, to: BattleCoord, cellSize = 5): number {
  if (from.y !== undefined || to.y !== undefined) {
    return Math.max(Math.abs(from.x - to.x), Math.abs((from.y ?? 0) - (to.y ?? 0))) * cellSize
  }
  return Math.abs(from.x - to.x)
}

export interface DiagonalRule {
  mode?: string
  steps?: number
}

/** Extra cells `steps` diagonals owe, mirroring `combat/diagonal.py`. */
export function diagonalExtraCells(mode: string | undefined, steps: number, taken = 0): number {
  if (steps <= 0) return 0
  if (mode === 'steep') return steps
  if (mode !== 'alternating') return 0
  let extra = 0
  for (let index = 0; index < steps; index += 1) {
    if ((taken + index) % 2) extra += 1
  }
  return extra
}

/** What one grid move costs: Chebyshev distance plus diagonal surcharge. */
export function movePriceFt(
  from: BattleCoord,
  to: BattleCoord,
  cellSize = 5,
  rule: DiagonalRule = {},
): number {
  if (from.y === undefined || to.y === undefined) return Math.abs(to.x - from.x)
  const dx = Math.abs(to.x - from.x)
  const dy = Math.abs(to.y - from.y)
  const diagonals = Math.min(dx, dy)
  const extra = diagonalExtraCells(rule.mode, diagonals, Math.max(0, Number(rule.steps) || 0))
  return (Math.max(dx, dy) + extra) * cellSize
}

export const LINE_STEP = 5
const LINE_MIN_SPAN = 30

export interface LineExtent {
  min: number
  max: number
  ticks: number[]
}

export function lineExtent(tokens: BattleToken[], movementRemaining: number): LineExtent {
  const xs = tokens.length ? tokens.map(token => token.coord.x) : [0]
  const min = Math.floor((Math.min(0, ...xs) - movementRemaining) / LINE_STEP) * LINE_STEP
  const max = Math.ceil((Math.max(LINE_MIN_SPAN, ...xs) + movementRemaining) / LINE_STEP) * LINE_STEP
  const count = Math.max(1, (max - min) / LINE_STEP + 1)
  return { min, max, ticks: Array.from({ length: count }, (_, index) => min + index * LINE_STEP) }
}

export interface LineSlot {
  index: number
  lane: number
}

export function lineSlots(tokens: BattleToken[], extent: LineExtent, minGap = 2): Map<string, LineSlot> {
  const slots = new Map<string, LineSlot>()
  const lanes: number[][] = []
  for (const token of tokens) {
    const index = Math.max(0, Math.min(
      extent.ticks.length - 1,
      Math.round((token.coord.x - extent.min) / LINE_STEP),
    ))
    let lane = lanes.findIndex(row => row.every(other => Math.abs(other - index) >= minGap))
    if (lane < 0) {
      lanes.push([])
      lane = lanes.length - 1
    }
    lanes[lane]!.push(index)
    slots.set(token.id, { index, lane })
  }
  return slots
}

export function lineLaneCount(slots: Map<string, LineSlot>): number {
  let lanes = 1
  for (const slot of slots.values()) lanes = Math.max(lanes, slot.lane + 1)
  return lanes
}

export interface GridCell {
  x: number
  y: number
}

export function gridCellKey(x: number, y: number): string {
  return `${x},${y}`
}

export function difficultCellKeys(board: RulesetGridBoard): Set<string> {
  const marked = board.terrain?.difficult || []
  return new Set(marked.map(([x, y]) => gridCellKey(x, y)))
}

export function deepWaterCellKeys(board: RulesetGridBoard): Set<string> {
  const marked = board.terrain?.deep_water || []
  return new Set(marked.map(([x, y]) => gridCellKey(x, y)))
}

interface GridPlacement {
  x: number
  y: number
  w: number
  h: number
}

function placementOf(token: BattleToken): GridPlacement {
  return {
    x: token.coord.x,
    y: token.coord.y ?? 0,
    w: token.footprint?.w ?? 1,
    h: token.footprint?.h ?? 1,
  }
}

function footprintCells(p: GridPlacement): Array<[number, number]> {
  const cells: Array<[number, number]> = []
  for (let dx = 0; dx < p.w; dx += 1) {
    for (let dy = 0; dy < p.h; dy += 1) cells.push([p.x + dx, p.y + dy])
  }
  return cells
}

function anchorOf(p: GridPlacement): [number, number] {
  return [p.x + p.w / 2, p.y + p.h / 2]
}

function orientation(ax: number, ay: number, bx: number, by: number, cx: number, cy: number): number {
  return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
}

function onSegment(ax: number, ay: number, bx: number, by: number, cx: number, cy: number): boolean {
  return Math.min(ax, bx) <= cx && cx <= Math.max(ax, bx)
    && Math.min(ay, by) <= cy && cy <= Math.max(ay, by)
}

function segmentsCross(
  ax: number, ay: number, bx: number, by: number,
  cx: number, cy: number, dx: number, dy: number,
): boolean {
  const o1 = orientation(ax, ay, bx, by, cx, cy)
  const o2 = orientation(ax, ay, bx, by, dx, dy)
  const o3 = orientation(cx, cy, dx, dy, ax, ay)
  const o4 = orientation(cx, cy, dx, dy, bx, by)
  if ((o1 > 0) !== (o2 > 0) && (o3 > 0) !== (o4 > 0)) return true
  if (o1 === 0 && onSegment(ax, ay, bx, by, cx, cy)) return true
  if (o2 === 0 && onSegment(ax, ay, bx, by, dx, dy)) return true
  if (o3 === 0 && onSegment(cx, cy, dx, dy, ax, ay)) return true
  if (o4 === 0 && onSegment(cx, cy, dx, dy, bx, by)) return true
  return false
}

function blocksMovement(wall: RulesetGridWall): boolean {
  if (wall.blocks_movement === false) return false
  if (wall.door === false) return true
  return wall.door_state !== 'open'
}

export function gridWallBlocks(
  walls: RulesetGridBoard['walls'],
  start: GridCell,
  end: GridCell,
  footprint?: { w: number; h: number },
): boolean {
  const w = footprint?.w ?? 1
  const h = footprint?.h ?? 1
  const [ax, ay] = anchorOf({ x: start.x, y: start.y, w, h })
  const [bx, by] = anchorOf({ x: end.x, y: end.y, w, h })
  return (walls || []).some(wall => (
    blocksMovement(wall)
    && segmentsCross(ax, ay, bx, by, wall.x0, wall.y0, wall.x1, wall.y1)
  ))
}

export function gridReachableCells(
  board: RulesetGridBoard,
  tokens: BattleToken[],
  actorId: string,
  movementRemaining: number,
  diagonal: DiagonalRule = {},
): Set<string> {
  const reachable = new Set<string>()
  const mover = tokens.find(token => token.id === actorId)
  if (!mover || mover.coord.y === undefined) return reachable
  const start = placementOf(mover)
  const cellSize = Math.max(1, Number(board.cell_size) || 5)
  const budget = Math.max(0, movementRemaining)
  if (budget < cellSize) return reachable
  const occupied = new Set<string>()
  for (const token of tokens) {
    if (token.id === actorId || token.coord.y === undefined) continue
    for (const [cx, cy] of footprintCells(placementOf(token))) occupied.add(gridCellKey(cx, cy))
  }
  const walls = board.walls || []
  const bogged = difficultCellKeys(board)
  const soaked = deepWaterCellKeys(board)
  for (let x = 0; x + start.w <= board.width; x += 1) {
    for (let y = 0; y + start.h <= board.height; y += 1) {
      if (x === start.x && y === start.y) continue
      const target: GridPlacement = { x, y, w: start.w, h: start.h }
      const overBog = footprintCells(target).some(([cx, cy]) => bogged.has(gridCellKey(cx, cy)))
      const overWater = footprintCells(target).some(([cx, cy]) => soaked.has(gridCellKey(cx, cy)))
      const price = movePriceFt(start, { x, y }, cellSize, diagonal)
        + (overBog ? cellSize : 0)
        + (overWater ? cellSize : 0)
      if (price > budget) continue
      if (footprintCells(target).some(([cx, cy]) => occupied.has(gridCellKey(cx, cy)))) continue
      if (gridWallBlocks(walls, start, target, { w: start.w, h: start.h })) continue
      reachable.add(gridCellKey(x, y))
    }
  }
  return reachable
}

/** Column label: 0 -> A, 25 -> Z, 26 -> AA. */
export function columnLabel(index: number): string {
  let n = index
  let label = ''
  do {
    label = String.fromCharCode(65 + (n % 26)) + label
    n = Math.floor(n / 26) - 1
  } while (n >= 0)
  return label
}

/** Two-letter initials for a token medallion. */
export function tokenInitials(name: string): string {
  const trimmed = String(name || '').trim()
  if (!trimmed) return '?'
  const parts = trimmed.split(/\s+/).filter(Boolean)
  if (parts.length >= 2) return `${parts[0]![0]}${parts[1]![0]}`.toUpperCase()
  return trimmed.slice(0, 2).toUpperCase()
}

/** Stable per-token hue: enemies warm, allies cool; display only. */
export function tokenHue(token: BattleToken): number {
  let hash = 0
  for (const char of token.name) hash = (hash * 31 + char.codePointAt(0)!) % 360
  const hue = token.side === 'enemy' ? 352 + (hash % 20) - 10 : 196 + (hash % 64)
  return ((hue % 360) + 360) % 360
}

/** Short label under a token medallion (first 9 chars + ellipsis). */
export function shortName(name: string): string {
  const trimmed = name.trim()
  return trimmed.length > 10 ? `${trimmed.slice(0, 9)}…` : trimmed
}

/** Threshold color for a token HP bar. */
export function hpBarColor(ratio: number): string {
  if (ratio > 0.55) return '#3ea875'
  if (ratio > 0.25) return '#d99838'
  return '#d65353'
}

/** SVG path for a directional light cone. */
export function lightConePath(
  cx: number, cy: number, radius: number, rotationDeg: number, angleDeg: number,
): string {
  const half = ((angleDeg / 2) * Math.PI) / 180
  const center = (rotationDeg * Math.PI) / 180
  const start = center - half
  const end = center + half
  const x1 = cx + radius * Math.cos(start)
  const y1 = cy + radius * Math.sin(start)
  const x2 = cx + radius * Math.cos(end)
  const y2 = cy + radius * Math.sin(end)
  const largeArc = angleDeg > 180 ? 1 : 0
  return `M${cx} ${cy}L${x1.toFixed(2)} ${y1.toFixed(2)}A${radius.toFixed(2)} ${radius.toFixed(2)} 0 ${largeArc} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}Z`
}
