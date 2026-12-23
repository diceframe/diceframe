import { gridCellKey, type GridCell } from './battleView'
import type { RulesetGridBoard } from '@/features/rulesets/contracts/playContract'

/**
 * Reads the server-projected visible-cell set (`"x,y"` strings or `[x, y]`
 * pairs). The client never computes visibility itself (master spec I-5): an
 * absent field means the server projected no answer (no party observer), and
 * the fog layer stays off rather than inventing one locally.
 */
export function visibleCells(
  board: Pick<RulesetGridBoard, 'visible_cells'>,
): Set<string> {
  const cells = new Set<string>()
  if (!Array.isArray(board.visible_cells)) return cells
  for (const raw of board.visible_cells) {
    if (typeof raw === 'string') {
      cells.add(raw)
    } else if (Array.isArray(raw) && raw.length >= 2) {
      cells.add(gridCellKey(Number(raw[0]), Number(raw[1])))
    }
  }
  return cells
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
