/**
 * WorldX-inspired smooth anti-jitter pathfinding on an 86x48 navigation grid.
 * Features:
 * - 4-way A* with wall-adjacency repulsion (EDGE_COST = 3) so characters walk
 *   naturally down street centers rather than scraping walls or river banks
 * - Staircase rebalancing (eliminates zigzag micro-turns)
 * - Orthogonal shortcut simplification (clean straight waypoints)
 * - Spiral nearest-walkable fallback
 * - Face-to-face dialogue pair positioning (~54px comfortable spacing)
 */

import { NAV_CELL, NAV_COLS, NAV_ROWS, navCellToWorld, worldToNavCell } from './worldMaps'

export interface NavCell {
  col: number
  row: number
}

export interface WorldPoint {
  x: number
  y: number
}

const EDGE_COST = 3
const DIRS: ReadonlyArray<[number, number]> = [
  [1, 0],
  [-1, 0],
  [0, 1],
  [0, -1],
]

export function isWalkable(grid: Uint8Array, col: number, row: number): boolean {
  if (col < 0 || row < 0 || col >= NAV_COLS || row >= NAV_ROWS) return false
  return grid[row * NAV_COLS + col] === 1
}

function isAdjacentToBlocked(grid: Uint8Array, col: number, row: number): boolean {
  for (const [dc, dr] of DIRS) {
    if (!isWalkable(grid, col + dc, row + dr)) return true
  }
  return false
}

export function findNearestWalkable(grid: Uint8Array, col: number, row: number, maxRadius = 14): NavCell {
  const c0 = Math.max(0, Math.min(NAV_COLS - 1, col))
  const r0 = Math.max(0, Math.min(NAV_ROWS - 1, row))
  if (isWalkable(grid, c0, r0)) return { col: c0, row: r0 }
  for (let rad = 1; rad <= maxRadius; rad++) {
    for (let dr = -rad; dr <= rad; dr++) {
      for (let dc = -rad; dc <= rad; dc++) {
        if (Math.abs(dc) !== rad && Math.abs(dr) !== rad) continue
        if (isWalkable(grid, c0 + dc, r0 + dr)) {
          return { col: c0 + dc, row: r0 + dr }
        }
      }
    }
  }
  return { col: c0, row: r0 }
}

/** Check if an axis-aligned or clean segment between two cells stays completely walkable. */
function segmentWalkable(grid: Uint8Array, a: NavCell, b: NavCell): boolean {
  const steps = Math.max(Math.abs(b.col - a.col), Math.abs(b.row - a.row))
  if (steps === 0) return true
  for (let i = 1; i <= steps; i++) {
    const t = i / steps
    const c = Math.round(a.col + (b.col - a.col) * t)
    const r = Math.round(a.row + (b.row - a.row) * t)
    if (!isWalkable(grid, c, r)) return false
  }
  return true
}

/** Collapse staircase zigzags into crisp L-shaped or diagonal-clean waypoints. */
function simplifyWaypoints(grid: Uint8Array, cells: NavCell[]): NavCell[] {
  if (cells.length <= 2) return cells
  const out: NavCell[] = [cells[0]]
  let anchorIdx = 0
  while (anchorIdx < cells.length - 1) {
    let furthest = anchorIdx + 1
    // Greedy lookahead (line-of-sight string-pulling on grid)
    const maxLook = Math.min(cells.length - 1, anchorIdx + 18)
    for (let j = maxLook; j > anchorIdx + 1; j--) {
      if (segmentWalkable(grid, cells[anchorIdx], cells[j])) {
        furthest = j
        break
      }
    }
    out.push(cells[furthest])
    anchorIdx = furthest
  }
  return out
}

export function findSmoothPath(
  grid: Uint8Array,
  startWorld: WorldPoint,
  goalWorld: WorldPoint,
): WorldPoint[] {
  const rawStart = worldToNavCell(startWorld.x, startWorld.y)
  const rawGoal = worldToNavCell(goalWorld.x, goalWorld.y)
  const start = findNearestWalkable(grid, rawStart.col, rawStart.row)
  const goal = findNearestWalkable(grid, rawGoal.col, rawGoal.row)

  if (start.col === goal.col && start.row === goal.row) {
    return [navCellToWorld(goal.col, goal.row)]
  }

  const total = NAV_COLS * NAV_ROWS
  const gScore = new Float32Array(total).fill(1e9)
  const fScore = new Float32Array(total).fill(1e9)
  const cameFrom = new Int32Array(total).fill(-1)
  const closed = new Uint8Array(total)

  const startIdx = start.row * NAV_COLS + start.col
  const goalIdx = goal.row * NAV_COLS + goal.col
  gScore[startIdx] = 0
  fScore[startIdx] = Math.abs(goal.col - start.col) + Math.abs(goal.row - start.row)

  const open: number[] = [startIdx]
  let iterations = 0
  const maxIterations = 2400

  while (open.length > 0 && iterations++ < maxIterations) {
    let bestPos = 0
    let bestIdx = open[0]
    let bestF = fScore[bestIdx]
    for (let i = 1; i < open.length; i++) {
      const idx = open[i]
      if (fScore[idx] < bestF) {
        bestF = fScore[idx]
        bestIdx = idx
        bestPos = i
      }
    }
    if (bestIdx === goalIdx) break
    open.splice(bestPos, 1)
    if (closed[bestIdx]) continue
    closed[bestIdx] = 1

    const curCol = bestIdx % NAV_COLS
    const curRow = (bestIdx - curCol) / NAV_COLS
    const prevIdx = cameFrom[bestIdx]
    const prevCol = prevIdx >= 0 ? prevIdx % NAV_COLS : curCol
    const prevRow = prevIdx >= 0 ? (prevIdx - prevCol) / NAV_COLS : curRow

    for (const [dc, dr] of DIRS) {
      const nc = curCol + dc
      const nr = curRow + dr
      if (!isWalkable(grid, nc, nr)) continue
      const nIdx = nr * NAV_COLS + nc
      if (closed[nIdx]) continue

      // Base step + wall-adjacency repulsion + tiny turn penalty to keep walks straight
      let stepCost = 1.0
      if (nIdx !== goalIdx && isAdjacentToBlocked(grid, nc, nr)) {
        stepCost += EDGE_COST
      }
      if (prevIdx >= 0 && (nc - curCol !== curCol - prevCol || nr - curRow !== curRow - prevRow)) {
        stepCost += 0.25
      }

      const tentative = gScore[bestIdx] + stepCost
      if (tentative < gScore[nIdx]) {
        cameFrom[nIdx] = bestIdx
        gScore[nIdx] = tentative
        fScore[nIdx] = tentative + Math.abs(goal.col - nc) + Math.abs(goal.row - nr)
        open.push(nIdx)
      }
    }
  }

  if (cameFrom[goalIdx] === -1) {
    return []
  }

  const rawCells: NavCell[] = []
  let cur = goalIdx
  while (cur !== -1) {
    const col = cur % NAV_COLS
    const row = (cur - col) / NAV_COLS
    rawCells.push({ col, row })
    if (cur === startIdx) break
    cur = cameFrom[cur]
  }
  rawCells.reverse()

  const simplified = simplifyWaypoints(grid, rawCells)
  return simplified.slice(1).map((c) => navCellToWorld(c.col, c.row))
}

/**
 * Pick two clean walkable positions facing each other (~56px apart horizontally)
 * around a meeting anchor so two talking NPCs never overlap or stand in water.
 */
export function findDialoguePairPositions(
  grid: Uint8Array,
  anchor: WorldPoint,
): { posA: WorldPoint; posB: WorldPoint } {
  const base = findNearestWalkable(grid, Math.floor(anchor.x / NAV_CELL), Math.floor(anchor.y / NAV_CELL))
  const candidates: Array<[number, number]> = [
    [-2, 0],
    [2, 0],
    [-2, 1],
    [2, 1],
    [-2, -1],
    [2, -1],
  ]
  for (let i = 0; i < candidates.length; i += 2) {
    const [daC, daR] = candidates[i]
    const [dbC, dbR] = candidates[i + 1]
    if (isWalkable(grid, base.col + daC, base.row + daR) && isWalkable(grid, base.col + dbC, base.row + dbR)) {
      return {
        posA: navCellToWorld(base.col + daC, base.row + daR),
        posB: navCellToWorld(base.col + dbC, base.row + dbR),
      }
    }
  }
  const cWorld = navCellToWorld(base.col, base.row)
  return {
    posA: { x: cWorld.x - 28, y: cWorld.y },
    posB: { x: cWorld.x + 28, y: cWorld.y },
  }
}
