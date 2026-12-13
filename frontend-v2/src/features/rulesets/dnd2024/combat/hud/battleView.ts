import type {
  CharacterPortrait, RulesetCombatTarget, RulesetGridBoard, RulesetGridWall,
} from '@/api/types'

/**
 * Presentation model for the combat HUD.
 *
 * The HUD never reads `actor.position` directly: every layout goes through
 * `BattleCoord`, so adding an axis (y, height, zones…) means adding a layout
 * and a distance rule here, not touching the panel.
 */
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
  /**
   * Temporary HP in front of `hp` (S0-IT4b). Deliberately not folded into `hp`
   * and not part of `hpRatio`: the buffer is spent before real damage, and
   * stretching the bar for it would misreport how close to 0 a character is.
   */
  tempHp: number
  armorClass?: number
  conditions: string[]
  coord: BattleCoord
  isCurrent: boolean
  /** Out of the fight: an enemy at 0 HP, or anyone who is dead. */
  isDefeated: boolean
  /** A party member at 0 HP who is still making death saves (or is stable). */
  isDying: boolean
  isOwn: boolean
  /** 角色卡上的头像；战斗本身不带美术，缺省时 HUD 用首字母块。 */
  portrait?: CharacterPortrait | null
  /** Grid footprint in cells; undefined for theater tokens. */
  footprint?: { w: number; h: number }
  /**
   * Zones that bear on this token right now (S0-GEO2). Empty for theater
   * combat: the server only projects area membership on a board. A non-empty
   * list is the "this unit is really affected" signal — not merely "inside the
   * template", which the server already filtered out.
   */
  zoneIds: string[]
}

/** Which layout component draws a given server `position_mode`. */
export type BattlefieldLayoutKind = 'line' | 'grid' | 'list'

// `theater` is the single-axis track; `grid` is the square board (workplan
// §6.14). New modes register here; unknown modes degrade to a plain roster
// instead of guessing at coordinates.
const LAYOUT_BY_POSITION_MODE: Record<string, BattlefieldLayoutKind> = {
  theater: 'line',
  grid: 'grid',
}

export function battlefieldLayoutFor(positionMode: string | undefined): BattlefieldLayoutKind {
  return LAYOUT_BY_POSITION_MODE[String(positionMode || 'theater')] ?? 'list'
}

export function buildBattleTokens(
  actors: RulesetCombatTarget[],
  currentActorId: string,
  ownActorId: string,
  portraitFor?: (actor: RulesetCombatTarget) => CharacterPortrait | null,
): BattleToken[] {
  return actors.map((actor) => {
    const maxHp = Math.max(1, Number(actor.max_hp) || 1)
    const hp = Number(actor.hp) || 0
    const dead = Boolean(actor.conditions?.dead)
    const down = hp <= 0 && actor.kind !== 'enemy' && !dead
    // Grid coordinates come from the combat-owned spatial_position; theater
    // keeps the single-axis `position`. The client never merges scene coords.
    const spatial = actor.spatial_position
    const coord: BattleCoord = spatial
      ? { x: Number(spatial.x) || 0, y: Number(spatial.y) || 0 }
      : { x: Number(actor.position || 0) }
    const footprint = spatial?.footprint
      ? { w: Math.max(1, Number(spatial.footprint.w) || 1), h: Math.max(1, Number(spatial.footprint.h) || 1) }
      : undefined
    return {
      id: actor.actor_id,
      name: actor.name,
      side: actor.kind === 'enemy' ? 'enemy' : 'ally',
      hp,
      maxHp: Number(actor.max_hp) || 0,
      hpRatio: Math.max(0, Math.min(1, hp / maxHp)),
      tempHp: Number(actor.temp_hp) || 0,
      armorClass: actor.armor_class,
      conditions: Object.keys(actor.conditions || {}),
      coord,
      footprint,
      zoneIds: Array.isArray(actor.zones) ? actor.zones.map(String) : [],
      isCurrent: actor.actor_id === currentActorId,
      isDefeated: dead || (hp <= 0 && !down),
      isDying: down,
      isOwn: actor.actor_id === `player:${ownActorId}`,
      portrait: portraitFor ? portraitFor(actor) : null,
    }
  })
}

/**
 * Distance in feet between two coordinates; the single place that knows the
 * metric. Grid coords (both carry `y`) use the D&D 2024 Chebyshev rule — every
 * step, diagonals included, costs one cell — while theater stays single-axis.
 *
 * This is the **ruler**, and it stays the ruler even when the table prices a
 * diagonal differently: range, areas, cover and reach are all measured, not
 * walked. What a move costs is `movePriceFt` below.
 */
export function battleDistance(from: BattleCoord, to: BattleCoord, cellSize = 5): number {
  if (from.y !== undefined && to.y !== undefined) {
    return Math.max(Math.abs(from.x - to.x), Math.abs(from.y - to.y)) * cellSize
  }
  return Math.abs(from.x - to.x)
}

/**
 * The diagonal rule the table plays, as the server projects it on the move
 * action (`diagonal_mode` / `diagonal_steps`). Both travel with the budget so
 * the hint can never price a move the server will refuse.
 */
export interface DiagonalRule {
  mode?: string
  steps?: number
}

/**
 * Extra cells `steps` diagonals owe, mirroring `combat/diagonal.py`.
 *
 * `steps` is how many diagonals the turn has already crossed, so the first step
 * of a turn is cheap under `alternating`. The server remains authoritative: this
 * only decides what to paint as reachable.
 */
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

/**
 * What one grid move costs: the ruler's distance plus the diagonal surcharge.
 *
 * Deliberately not folded into `battleDistance`: a diagonally measured 10 ft gap
 * and a 15 ft walk to the cell ten feet away are both true, and the dock has to
 * say the second while the range labels say the first.
 */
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

// ── single-axis layout ──────────────────────────────────────────────────────

export const LINE_STEP = 5
const LINE_MIN_SPAN = 30

export interface LineExtent {
  min: number
  max: number
  ticks: number[]
}

/** Visible span: every actor, the default 30 ft stage, and one full move either way. */
export function lineExtent(tokens: BattleToken[], movementRemaining: number): LineExtent {
  const xs = tokens.length ? tokens.map(token => token.coord.x) : [0]
  const min = Math.floor((Math.min(0, ...xs) - movementRemaining) / LINE_STEP) * LINE_STEP
  const max = Math.ceil((Math.max(LINE_MIN_SPAN, ...xs) + movementRemaining) / LINE_STEP) * LINE_STEP
  const count = Math.max(1, (max - min) / LINE_STEP + 1)
  return { min, max, ticks: Array.from({ length: count }, (_, index) => min + index * LINE_STEP) }
}

export interface LineSlot {
  /** 0-based cell index along the axis. */
  index: number
  /** Stacking row; units closer than `minGap` cells never share a row. */
  lane: number
}

/**
 * Cards are wider than one 5 ft cell, so besides the same-cell case we also
 * push neighbours onto another row until they no longer overlap.
 */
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

// ── square-grid layout (workplan §6.14) ─────────────────────────────────────
//
// Pure geometry mirroring the server's `combat/spatial.py`. The reachability
// set is a *client hint only*: the server re-checks budget, occupancy and walls
// on every move intent. Coordinates are cells, never canvas pixels.

export interface GridCell {
  x: number
  y: number
}

export function gridCellKey(x: number, y: number): string {
  return `${x},${y}`
}

/**
 * The cells the map itself marks difficult (S0-TERRAIN2).
 *
 * Absent means none: every board written before the layer, and every theater
 * board, has no terrain block at all.
 */
export function difficultCellKeys(board: RulesetGridBoard): Set<string> {
  const marked = board.terrain?.difficult || []
  return new Set(marked.map(([x, y]) => gridCellKey(x, y)))
}

/** The cells the map marks as deep water, keyed for the reachability hint. */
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

/**
 * Whether this wall stops a walking token.
 *
 * The server already decided it: `blocks_movement` is false for a hedge or a
 * curtain, and `door_state` is `open` while the GM holds a door open. Reading
 * only the coordinates here would draw a board that disagrees with the engine --
 * a player could not click through a door the server would happily let them
 * walk through, and the hint would refuse a move the rules allow.
 */
function blocksMovement(wall: RulesetGridWall): boolean {
  if (wall.blocks_movement === false) return false
  if (wall.door === false) return true
  return wall.door_state !== 'open'
}

/** Whether the straight anchor-to-anchor segment crosses any blocking wall. */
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

/**
 * Cells the acting token may move to within its remaining budget, avoiding
 * occupied footprints and walls. Hint only — the server stays authoritative.
 *
 * The budget is spent at `movePriceFt`'s price, not at one cell per step: with
 * a diagonal variant on, "six cells away" can cost 45 feet, and a radius test
 * would paint cells the gate then refuses.
 */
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
  // The fallback is a straight-line estimate, so the bog price is charged once
  // per target rather than once per crossed cell: a lower bound, which shows
  // fewer cells than the server allows. Fewer is safe -- the player cannot
  // click a cell that the real price would have refused.
  const bogged = difficultCellKeys(board)
  const soaked = deepWaterCellKeys(board)
  for (let x = 0; x + start.w <= board.width; x += 1) {
    for (let y = 0; y + start.h <= board.height; y += 1) {
      if (x === start.x && y === start.y) continue
      const target: GridPlacement = { x, y, w: start.w, h: start.h }
      const overBog = footprintCells(target).some(([cx, cy]) => bogged.has(gridCellKey(cx, cy)))
      // Deep water is charged the same way and for the same reason: one price
      // per target, which is a lower bound on the real per-cell price. A
      // swimmer is charged here too, so the hint can hide a cell they could
      // actually use -- fewer is safe, and the server's own set is what gates
      // the click whenever it exists.
      const overWater = footprintCells(target).some(
        ([cx, cy]) => soaked.has(gridCellKey(cx, cy)),
      )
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

// ---- area templates (S0-GEO4) --------------------------------------------
//
// A cast's area is drawn from the server's shape fields, in **cells** — the same
// unit `area_origin` travels in. This is display only: "who is inside" is
// answered by the engine (`area_intersects_position`) and read off the preview's
// event batch, never recomputed here. A template that disagreed with the
// settlement would be a picture, not a verdict.

/** A point on the board in cells: `.0` is an intersection, `.5` a cell centre. */
export interface GridPoint {
  x: number
  y: number
}

export type AreaOverlay =
  | { kind: 'circle'; cx: number; cy: number; r: number }
  | { kind: 'rect'; x: number; y: number; w: number; h: number }
  | { kind: 'polygon'; points: GridPoint[] }

/**
 * What a **turned** template needs on top of its size (S0-GEO5).
 *
 * The caller passes this only when the server projected `area_aim: 'angle'`; the
 * table "which shapes turn" is `apex.needs_direction` on the server, and a
 * copy here is how the panel starts drawing a template for a cast the server
 * will refuse.
 */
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

/**
 * Shapes whose template does not turn: the origin is its centre.
 *
 * Cones, lines and face-origin cubes are absent: they are drawn through
 * `AreaAim`, and only when the server said the cast has an angle to choose.
 */
export const UNTURNED_AREA_SHAPES = new Set(['sphere', 'cylinder', 'emanation', 'cube'])

/** A token's footprint centre in cells (`.5` for a 1×1); `null` in theater. */
export function tokenAnchor(token: BattleToken | null): GridPoint | null {
  const coord = token?.coord
  if (!coord || typeof coord.y !== 'number') return null
  if (typeof coord.x !== 'number') return null
  const w = token?.footprint?.w ?? 1
  const h = token?.footprint?.h ?? 1
  return { x: coord.x + w / 2, y: coord.y + h / 2 }
}

/** What the board needs to draw — and to keep drawing — a pending placement. */
export interface PlacementState {
  /** The next click picks the point. */
  armed: boolean
  /** The point already picked, in cells; the template stays up after the picker closes. */
  origin: GridPoint | null
  overlay: AreaOverlay | null
}

/**
 * The template for one cast, or null when it cannot be drawn.
 *
 * 2024 measures a sphere by radius and a cube by edge length, and the engine
 * centres both on the origin, so both are plain `size_ft / cell_size` spans.
 * When `aim` is given the shape turns (cone, line, face-origin cube) and the
 * polygon is built from the same three formulas `spatial._rotated_shape` uses.
 * Without `aim`, a shape outside `UNTURNED_AREA_SHAPES` gets no template:
 * drawing a circle for a cone would be a picture of something this panel
 * cannot place.
 */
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
  // Normal: rotated 90° counter-clockwise, used for the line's width and the
  // face cube's two back corners.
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

/**
 * The eight points a cone or a line may open from, in the engine's own order:
 * the four edge midpoints (N, W, E, S), then the four corners (NW, NE, SW, SE).
 *
 * Mirrors `apex.footprint_apexes`. `[]` for a token with no grid coordinate,
 * which is theater: it has no second dimension to open from.
 */
export function footprintApexes(token: BattleToken | null): GridPoint[] {
  const coord = token?.coord
  if (!coord || typeof coord.x !== 'number' || typeof coord.y !== 'number') return []
  const x = coord.x
  const y = coord.y
  // Clamp malformed footprints the same way the engine's `apex.footprint_apexes`
  // does (`max(1, ...)`): a 0 must never fold every apex onto the anchor.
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

/** Signed shoelace area of a closed polygon, in cells². */
function polygonArea(points: GridPoint[]): number {
  let sum = 0
  for (let index = 0; index < points.length; index += 1) {
    const a = points[index]
    const b = points[(index + 1) % points.length]
    sum += a.x * b.y - b.x * a.y
  }
  return Math.abs(sum) / 2
}

/** Keep the part of a polygon where `side(p) >= 0`, as the engine's clipper does. */
function clipSide(points: GridPoint[], side: (p: GridPoint) => number): GridPoint[] {
  const kept: GridPoint[] = []
  for (let index = 0; index < points.length; index += 1) {
    const a = points[index]
    const b = points[(index + 1) % points.length]
    const da = side(a)
    const db = side(b)
    if (da >= 0) kept.push(a)
    if ((da >= 0) !== (db >= 0)) {
      const t = da / (da - db)
      kept.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t })
    }
  }
  return kept
}

/** How much of this polygon covers the token's footprint, in cells². */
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
 * Where the server will open this cone or line from, so the overlay draws the
 * template the cast will actually settle.
 *
 * The rule is `apex.turn_origin`: among the apexes whose template does not
 * cover the caster's own footprint, the one whose bearing is closest to the aim.
 * Without this the overlay would keep drawing from the footprint centre while
 * the server settled from an edge -- 3 of 8 cells apart on a straight aim, 5 on
 * a diagonal, and the picture would disagree with the damage.
 *
 * A face-origin cube keeps the centre: its apex is the face it opens from, not a
 * point, and the server still derives it that way (S0-GEO6 §6).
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
  // The engine's `_AREA_TOUCH_EPSILON_FT2` is 1e-6 ft²; this geometry is in cells.
  const touching = 1e-6 / (cell * cell)
  // The engine's `apex.TIE_EPSILON_RAD` is 1e-9 rad; a bare `<` would resolve an
  // exact tie (22.5°, 112.5°, 292.5° and their mirrors) by one ULP, and the two
  // sides would then pick apexes half a cell apart -- the preview disagreeing with
  // the damage, which is the one thing this function exists to prevent.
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
