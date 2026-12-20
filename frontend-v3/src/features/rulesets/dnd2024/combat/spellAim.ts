import type { GridPoint } from './battleView'

/**
 * The angle a turned area points along, from the caster to what was aimed at.
 * Degrees, 0 = +x, y grows downward (matching engine axes).
 */
export function aimDegrees(from: GridPoint | null, to: GridPoint | null): number | null {
  if (!from || !to) return null
  const dx = to.x - from.x
  const dy = to.y - from.y
  if (!Number.isFinite(dx) || !Number.isFinite(dy)) return null
  if (dx === 0 && dy === 0) return null
  return Math.round((Math.atan2(dy, dx) * 180) / Math.PI)
}
