export type PlayDockSide = 'left' | 'right'
export type PlayRailToolId = 'character' | 'party' | 'scene' | 'gm'

const DOCK_SIDE_KEY = 'diceframe_play_dock_side_v1'

export function readPlayDockSide(): PlayDockSide {
  if (typeof localStorage === 'undefined') return 'left'
  return localStorage.getItem(DOCK_SIDE_KEY) === 'right' ? 'right' : 'left'
}

export function writePlayDockSide(side: PlayDockSide): void {
  if (typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(DOCK_SIDE_KEY, side)
  } catch {
    // Ignore storage failures in restricted contexts.
  }
}
