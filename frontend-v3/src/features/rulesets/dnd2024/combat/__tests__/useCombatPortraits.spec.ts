import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import { useCombatPortraits } from '../useCombatPortraits'

const mockCharacters = vi.fn()

vi.mock('@/api/modules/games', () => ({
  gamesApi: { characters: (...args: unknown[]) => mockCharacters(...args) },
}))

const goblin: CharacterPortrait = { kind: 'upload', id: 'goblin-face' }
const hero: CharacterPortrait = { kind: 'builtin', id: 'dnd2024:0' }

describe('useCombatPortraits', () => {
  beforeEach(() => {
    mockCharacters.mockReset()
  })

  it('maps player, enemy and name lookup keys from the roster', async () => {
    mockCharacters.mockResolvedValue({
      players: [{ user_id: 'u1', character_name: '  Mira  ', character_sheet: { portrait: hero } }],
      npcs: [{ npc_id: 'goblin-1', name: 'Goblin', portrait: goblin }],
    })
    const portraits = useCombatPortraits(() => 'web|a|bot')
    await portraits.loadCombatPortraits()

    expect(mockCharacters).toHaveBeenCalledWith('web|a|bot')
    expect(portraits.portraitForActor({ actor_id: 'player:u1' })).toEqual(hero)
    expect(portraits.portraitForActor({ actor_id: 'enemy:goblin-1' })).toEqual(goblin)
    // A companion row shares the bare roster id with the enemy entry.
    expect(portraits.portraitForActor({ actor_id: 'companion:goblin-1' })).toEqual(goblin)
    expect(portraits.portraitForActor({ actor_id: 'enemy:card-x', name: ' Goblin ' })).toEqual(goblin)
    expect(portraits.portraitForActor({ actor_id: 'player:someone', name: 'Mira' })).toEqual(hero)
    expect(portraits.portraitForActor({ actor_id: 'enemy:unknown', name: 'Nobody' })).toBeNull()
    // Portraits without a kind are ignored rather than cached as empty entries.
    mockCharacters.mockResolvedValue({
      players: [{ user_id: 'u2', character_sheet: { portrait: {} } }],
      npcs: [],
    })
    const empty = useCombatPortraits(() => 'web|b|bot')
    await empty.loadCombatPortraits()
    expect(empty.portraitForActor({ actor_id: 'player:u2' })).toBeNull()
  })

  it('loads the new game roster after a switch and ignores a late response from the old game', async () => {
    const gameKey = ref('web|old|bot')
    const portraits = useCombatPortraits(() => gameKey.value)
    let releaseOld: (value: unknown) => void = () => {}
    mockCharacters.mockImplementationOnce(() => new Promise((resolve) => { releaseOld = resolve }))
    const pending = portraits.loadCombatPortraits()

    portraits.reset()
    gameKey.value = 'web|fresh|bot'
    mockCharacters.mockResolvedValueOnce({
      players: [],
      npcs: [{ npc_id: 'goblin-1', name: 'Goblin', portrait: goblin }],
    })
    await portraits.loadCombatPortraits()
    expect(portraits.portraitForActor({ actor_id: 'enemy:goblin-1' })).toEqual(goblin)

    // The first game's response arrives late and must be discarded.
    releaseOld({ players: [], npcs: [{ npc_id: 'goblin-1', name: 'Goblin', portrait: hero }] })
    await pending
    expect(portraits.portraitForActor({ actor_id: 'enemy:goblin-1' })).toEqual(goblin)
    expect(mockCharacters.mock.calls.map(call => call[0])).toEqual([
      'web|old|bot', 'web|fresh|bot',
    ])
  })

  it('loads each game once, retries after a failed fetch, and resets back to empty', async () => {
    let key = 'web|a|bot'
    const portraits = useCombatPortraits(() => key)
    mockCharacters.mockRejectedValueOnce(new Error('offline'))
    await portraits.loadCombatPortraits()
    expect(portraits.portraitLoadedFor.value).toBe('')

    mockCharacters.mockResolvedValueOnce({
      players: [],
      npcs: [{ npc_id: 'goblin-1', name: 'Goblin', portrait: goblin }],
    })
    await portraits.loadCombatPortraits()
    await portraits.loadCombatPortraits()
    expect(mockCharacters).toHaveBeenCalledTimes(2)
    expect(portraits.portraitForActor({ actor_id: 'enemy:goblin-1' })).toEqual(goblin)

    key = 'web|b|bot'
    portraits.reset()
    expect(portraits.portraitForActor({ actor_id: 'enemy:goblin-1' })).toBeNull()
  })
})
