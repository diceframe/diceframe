import type { CSSProperties } from 'vue'

/**
 * Curated high-distinction teammate palette.
 * Ordered so consecutive party members (1..10) receive visually distinct hues
 * that stay legible in both dark and light themes via CSS `color-mix()`.
 */
export const TEAMMATE_COLOR_PALETTE: readonly string[] = [
  '#e8a848', // Amber Gold
  '#4ea8de', // Sky Cyan
  '#eb6b81', // Rose Coral
  '#3ec995', // Emerald Jade
  '#9d7ef2', // Violet Amethyst
  '#f28749', // Warm Tangerine
  '#32c5c5', // Deep Teal
  '#df6cc9', // Orchid Magenta
  '#6b93f5', // Periwinkle Blue
  '#9bc94d', // Meadow Lime
]

export interface RosterSeatLike {
  user_id?: string
  character_name?: string
  name?: string
}

function hashToPaletteIndex(key: string): number {
  let hash = 0
  for (let i = 0; i < key.length; i += 1) {
    hash = ((hash << 5) - hash + key.charCodeAt(i)) | 0
  }
  return Math.abs(hash) % TEAMMATE_COLOR_PALETTE.length
}

export function resolvePlayerColor(
  identifier: string | undefined | null,
  players?: readonly RosterSeatLike[],
): string {
  const key = String(identifier || '').trim()
  if (!key) return TEAMMATE_COLOR_PALETTE[0]!
  if (players?.length) {
    const byUid = players.findIndex(p => String(p.user_id || '').trim() === key)
    if (byUid >= 0) return TEAMMATE_COLOR_PALETTE[byUid % TEAMMATE_COLOR_PALETTE.length]!
    const lower = key.toLowerCase()
    const byName = players.findIndex(p =>
      String(p.character_name || p.name || '').trim().toLowerCase() === lower,
    )
    if (byName >= 0) return TEAMMATE_COLOR_PALETTE[byName % TEAMMATE_COLOR_PALETTE.length]!
  }
  return TEAMMATE_COLOR_PALETTE[hashToPaletteIndex(key)]!
}

export function playerColorStyle(
  identifier: string | undefined | null,
  players?: readonly RosterSeatLike[],
): CSSProperties {
  return { '--player-color': resolvePlayerColor(identifier, players) } as CSSProperties
}
