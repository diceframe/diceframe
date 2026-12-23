import { describe, expect, it } from 'vitest'
import type { GameSummary } from '@/api/types'
import { buildGameOptions } from '../gameOptions'

function game(overrides: Partial<GameSummary>): GameSummary {
  return { game_key: 'g1', ...overrides }
}

describe('buildGameOptions', () => {
  it('returns an empty list when there are no games', () => {
    expect(buildGameOptions([])).toEqual([])
  })

  it('labels games with world name and round, falling back to game key and round 1', () => {
    const options = buildGameOptions([
      game({ game_key: 'alpha', world_name: '灰烬港', round_number: 3 }),
      game({ game_key: 'beta', world_name: '', round_number: 0 }),
      game({ game_key: 'gamma' }),
    ])
    expect(options).toEqual([
      { value: 'alpha', label: '灰烬港 (R3)' },
      { value: 'beta', label: 'beta (R1)' },
      { value: 'gamma', label: 'gamma (R1)' },
    ])
  })

  it('preserves input order and game keys', () => {
    const options = buildGameOptions([
      game({ game_key: 'b', world_name: 'B', round_number: 2 }),
      game({ game_key: 'a', world_name: 'A', round_number: 1 }),
      game({ game_key: 'c', world_name: 'C', round_number: 9 }),
    ])
    expect(options.map(o => o.value)).toEqual(['b', 'a', 'c'])
    expect(options.map(o => o.label)).toEqual(['B (R2)', 'A (R1)', 'C (R9)'])
  })
})
