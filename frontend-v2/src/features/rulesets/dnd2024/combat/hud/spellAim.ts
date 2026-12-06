import type { GridPoint } from './battleView'

/**
 * The angle a **turned** area points along, from the caster to what was aimed at
 * (S0-GEO5 §3 D3).
 *
 * Two inputs mean the same thing and both land here: a cell on the board (the
 * player may aim at empty floor, which is the whole reason a cell is allowed),
 * and a token (what a face-origin cube already used). The server owns "who is
 * inside"; this only turns the aim into the one number the intent carries,
 * `direction_deg`.
 *
 * Degrees, not radians: the intent field is `direction_deg`, and the engine's
 * axes are the board's (x right, y down), so `atan2(dy, dx)` needs no flip.
 *
 * `null` when the aim is the caster's own point — an angle needs two points —
 * or when the caller has no source token (theater has no coordinates at all;
 * the panel answers that case with 0, see `spellAimDegrees`).
 */
export function aimDegrees(from: GridPoint | null, to: GridPoint | null): number | null {
  if (!from || !to) return null
  const dx = to.x - from.x
  const dy = to.y - from.y
  if (!Number.isFinite(dx) || !Number.isFinite(dy)) return null
  if (dx === 0 && dy === 0) return null
  return Math.round((Math.atan2(dy, dx) * 180) / Math.PI)
}
