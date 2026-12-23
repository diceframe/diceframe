import type { CharacterPortrait } from '@/api/types'
import type { RulesetCombatActor } from '@/features/rulesets/contracts/playContract'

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
