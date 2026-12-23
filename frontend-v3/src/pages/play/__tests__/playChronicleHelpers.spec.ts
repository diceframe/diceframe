import { describe, expect, it } from 'vitest'
import type { PlayerSeat } from '@/api/types'
import { chronicleRoundNumber, findChroniclePlayer, resolveChroniclePortrait } from '../playChronicleHelpers'

const players = [
  {
    user_id: 'u1',
    character_name: 'Aria',
    name: 'Aria',
    character_sheet: { portrait: { asset_id: 'p1' } },
  },
  {
    user_id: 'u2',
    character_name: 'Bram',
    name: 'Bram',
    portrait: { url: '/bram.png' },
  },
] as unknown as PlayerSeat[]

describe('playChronicleHelpers', () => {
  it('matches players by user id or character name and ignores blank keys', () => {
    expect(findChroniclePlayer(players, 'u1')?.character_name).toBe('Aria')
    expect(findChroniclePlayer(players, 'Bram')?.user_id).toBe('u2')
    expect(findChroniclePlayer(players, '  ')).toBeUndefined()
    expect(findChroniclePlayer(undefined, 'Aria')).toBeUndefined()
  })

  it('resolves top-level portrait before character sheet portrait', () => {
    expect(resolveChroniclePortrait(players, 'Bram')).toEqual({ url: '/bram.png' })
    expect(resolveChroniclePortrait(players, 'u1')).toEqual({ asset_id: 'p1' })
    expect(resolveChroniclePortrait(players, 'missing')).toBeNull()
  })

  it('derives round numbers from entry round with hidden-count fallback', () => {
    expect(chronicleRoundNumber({ round: 4 }, 0, 10)).toBe(4)
    expect(chronicleRoundNumber({}, 2, 10)).toBe(13)
  })
})
