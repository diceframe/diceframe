import { describe, expect, it } from 'vitest'
import { resolvePlayerColor, TEAMMATE_COLOR_PALETTE } from '../playerColor'

describe('resolvePlayerColor', () => {
  it('assigns distinct non-colliding palette colors for teammates in roster order', () => {
    const roster = [
      { user_id: 'u1', character_name: 'Alice' },
      { user_id: 'u2', character_name: 'Bob' },
      { user_id: 'u3', character_name: 'Cara' },
      { user_id: 'u4', character_name: 'Dave' },
    ]
    const colors = roster.map(p => resolvePlayerColor(p.user_id, roster))
    expect(new Set(colors).size).toBe(4)
    expect(colors[0]).toBe(TEAMMATE_COLOR_PALETTE[0])
    expect(colors[1]).toBe(TEAMMATE_COLOR_PALETTE[1])
    // Matches by character name fallback when uid is omitted
    expect(resolvePlayerColor('Cara', roster)).toBe(colors[2])
  })

  it('falls back deterministically for identifiers outside the roster', () => {
    const first = resolvePlayerColor('legacy-player-42')
    const second = resolvePlayerColor('legacy-player-42')
    expect(first).toBe(second)
    expect(TEAMMATE_COLOR_PALETTE).toContain(first)
  })
})
