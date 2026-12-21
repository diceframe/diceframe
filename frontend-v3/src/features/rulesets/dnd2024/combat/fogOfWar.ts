import { gridCellKey, type BattleToken, type GridCell } from './battleView'
import type { RulesetGridBoard, RulesetGridWall } from './types'

function segmentsIntersect(
  ax: number, ay: number, bx: number, by: number,
  cx: number, cy: number, dx: number, dy: number,
): boolean {
  const ccw = (px: number, py: number, qx: number, qy: number, rx: number, ry: number) =>
    (ry - py) * (qx - px) > (qy - py) * (rx - px)
  const d1 = ccw(ax, ay, cx, cy, dx, dy)
  const d2 = ccw(bx, by, cx, cy, dx, dy)
  const d3 = ccw(ax, ay, bx, by, cx, cy)
  const d4 = ccw(ax, ay, bx, by, dx, dy)
  return d1 !== d2 && d3 !== d4
}

export function hasLineOfSight(
  from: GridCell,
  to: GridCell,
  walls: readonly RulesetGridWall[],
): boolean {
  if (from.x === to.x && from.y === to.y) return true
  const ax = from.x + 0.5
  const ay = from.y + 0.5
  const bx = to.x + 0.5
  const by = to.y + 0.5
  for (const wall of walls) {
    if (wall.blocks_sight === false) continue
    if (wall.door && wall.door_state === 'open') continue
    if (segmentsIntersect(ax, ay, bx, by, wall.x0, wall.y0, wall.x1, wall.y1)) {
      return false
    }
  }
  return true
}

/**
 * Computes the set of grid cell keys (`"x,y"`) currently visible to allied
 * tokens on the board, respecting walls and vision radius. When the server
 * already projects explicit `visible_cells`, those are used directly.
 */
export function computeVisibleCells(
  board: RulesetGridBoard & { visible_cells?: Array<string | [number, number]> },
  tokens: readonly BattleToken[],
  visionCells = 12,
): Set<string> {
  if (Array.isArray(board.visible_cells) && board.visible_cells.length > 0) {
    const serverSet = new Set<string>()
    for (const raw of board.visible_cells) {
      if (typeof raw === 'string') {
        serverSet.add(raw)
      } else if (Array.isArray(raw) && raw.length >= 2) {
        serverSet.add(gridCellKey(Number(raw[0]), Number(raw[1])))
      }
    }
    return serverSet
  }

  const observers = tokens.filter(t => t.side !== 'enemy' && t.hp > 0)
  const sources = observers.length ? observers : tokens.filter(t => t.isCurrent)
  const visible = new Set<string>()
  if (!sources.length) {
    for (let y = 0; y < board.height; y += 1) {
      for (let x = 0; x < board.width; x += 1) visible.add(gridCellKey(x, y))
    }
    return visible
  }

  const walls = board.walls || []
  const maxSq = visionCells * visionCells
  for (let y = 0; y < board.height; y += 1) {
    for (let x = 0; x < board.width; x += 1) {
      const target = { x, y }
      for (const src of sources) {
        const dx = x - src.coord.x
        const dy = y - (src.coord.y ?? 0)
        if (dx * dx + dy * dy > maxSq) continue
        if (hasLineOfSight({ x: src.coord.x, y: src.coord.y ?? 0 }, target, walls)) {
          visible.add(gridCellKey(x, y))
          break
        }
      }
    }
  }
  return visible
}

/**
 * Builds discrete step-by-step cell centers from `from` to `to` for tactile
 * click-to-move footprint markers.
 */
export function buildMoveFootprints(from: GridCell, to: GridCell): GridCell[] {
  const steps: GridCell[] = []
  let cx = from.x
  let cy = from.y
  const maxSteps = Math.max(Math.abs(to.x - from.x), Math.abs(to.y - from.y))
  for (let i = 0; i < maxSteps && i < 32; i += 1) {
    if (cx < to.x) cx += 1
    else if (cx > to.x) cx -= 1
    if (cy < to.y) cy += 1
    else if (cy > to.y) cy -= 1
    steps.push({ x: cx, y: cy })
  }
  return steps
}
