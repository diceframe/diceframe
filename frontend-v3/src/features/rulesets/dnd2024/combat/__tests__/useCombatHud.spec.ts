import { defineComponent, nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { GameplayResponse } from '@/api/modules/rulesetGameplay'
import type { CharacterPortrait } from '@/api/types'
import type { BattleToken } from '../battleView'
import type { Floater } from '../feedback'
import type { RulesetCombatActor } from '@/features/rulesets/contracts/playContract'
import { useCombatHud } from '../useCombatHud'

const mockCharacters = vi.fn()

vi.mock('@/api/modules/games', () => ({
  gamesApi: { characters: (...args: unknown[]) => mockCharacters(...args) },
}))

const goblin: CharacterPortrait = { kind: 'upload', id: 'goblin-face' }
const otherGoblin: CharacterPortrait = { kind: 'upload', id: 'other-goblin-face' }

interface HudVm {
  tokens: BattleToken[]
  floaters: Floater[]
  gameplayRes: GameplayResponse | null
}

const Host = defineComponent({
  props: { gameKey: { type: String, required: true } },
  setup(props) {
    const actors = ref<RulesetCombatActor[]>([
      { actor_id: 'player:hero', name: 'Hero', kind: 'player', hp: 20, max_hp: 20 },
      { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', hp: 7, max_hp: 7 },
    ])
    const gameplayRes = ref<GameplayResponse | null>(null)
    const hud = useCombatHud({
      gameKey: () => props.gameKey,
      actors: () => actors.value,
      currentActorId: () => 'player:hero',
      ownActorId: 'hero',
      gameplayRes: () => gameplayRes.value,
      t: (key: string) => `T:${key}`,
    })
    return { ...hud, gameplayRes }
  },
  template: '<div />',
})

describe('useCombatHud', () => {
  beforeEach(() => {
    mockCharacters.mockReset()
  })

  it('builds tokens with roster portraits and floats resolved results until the game switches', async () => {
    mockCharacters.mockResolvedValue({
      players: [],
      npcs: [{ npc_id: 'goblin-1', name: 'Goblin', portrait: goblin }],
    })
    const wrapper = mount(Host, { props: { gameKey: 'web|old|bot' } })
    await flushPromises()
    const vm = wrapper.vm as unknown as HudVm
    expect(mockCharacters).toHaveBeenCalledWith('web|old|bot')
    expect(vm.tokens.find(token => token.id === 'enemy:goblin-1')?.portrait).toEqual(goblin)
    expect(vm.tokens.find(token => token.id === 'player:hero')?.portrait).toBeNull()

    vm.gameplayRes = {
      result: {
        resolved_event_batches: [{
          events: [
            { type: 'intent.submitted' },
            { type: 'check.resolved', kind: 'attack', target_id: 'enemy:goblin-1', success: true },
            { type: 'resource.changed', resource: 'hp', target_id: 'enemy:goblin-1', delta: -8 },
          ],
        }],
      },
    }
    await nextTick()
    expect(vm.floaters.map(item => [item.targetId, item.kind, item.text])).toEqual([
      ['enemy:goblin-1', 'damage', '-8'],
    ])

    // A plain gameplay refresh without resolved events keeps the floaters.
    vm.gameplayRes = { gameplay: { state_version: 2 } }
    await nextTick()
    expect(vm.floaters).toHaveLength(1)

    mockCharacters.mockResolvedValue({
      players: [],
      npcs: [{ npc_id: 'goblin-1', name: 'Goblin', portrait: otherGoblin }],
    })
    await wrapper.setProps({ gameKey: 'web|fresh|bot' })
    await flushPromises()
    expect(mockCharacters.mock.calls.map(call => call[0])).toEqual([
      'web|old|bot', 'web|fresh|bot',
    ])
    expect(vm.floaters).toEqual([])
    expect(vm.tokens.find(token => token.id === 'enemy:goblin-1')?.portrait).toEqual(otherGoblin)
    wrapper.unmount()
  })
})
