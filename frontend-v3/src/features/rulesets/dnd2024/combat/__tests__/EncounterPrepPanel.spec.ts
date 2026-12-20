import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import EncounterPrepPanel from '../EncounterPrepPanel.vue'

const {
  fetchActiveTacticalScene,
  planTemporaryEncounter,
  prepareEncounterMap,
} = vi.hoisted(() => ({
  fetchActiveTacticalScene: vi.fn(),
  planTemporaryEncounter: vi.fn(),
  prepareEncounterMap: vi.fn(),
}))

vi.mock('@/api/modules/rulesetGameplay', async () => {
  const actual = await vi.importActual<typeof import('@/api/modules/rulesetGameplay')>('@/api/modules/rulesetGameplay')
  return {
    ...actual,
    rulesetGameplayApi: {
      ...actual.rulesetGameplayApi,
      fetchActiveTacticalScene,
      planTemporaryEncounter,
      prepareEncounterMap,
    },
  }
})

describe('EncounterPrepPanel Wave 1 fixes', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    fetchActiveTacticalScene.mockReset().mockResolvedValue({ scene: null })
    planTemporaryEncounter.mockReset().mockResolvedValue({
      encounter: {
        title: 'Ambush',
        enemies: [
          {
            id: 'enemy_1',
            name: 'Goblin',
            hp: 7,
            armor_class: 15,
            speed: 30,
            position: 25,
            initiative_modifier: 2,
            challenge_rating: '1/4',
            monster_ref: 'srd:goblin',
            attacks: [{ id: 'scimitar', name: 'Scimitar', attack_bonus: 4, damage: '1d6+2', range: 5, long_range: 5 }],
          },
        ],
      },
    })
    prepareEncounterMap.mockReset().mockResolvedValue({ scene_id: 'scene-auto-1' })
  })

  it('preserves challenge_rating and monster_ref on AI temporary encounters and auto-prepares 2D grid map by default', async () => {
    const wrapper = mount(EncounterPrepPanel, {
      props: {
        gameKey: 'web|test|bot',
        actorId: 'gm_1',
        isGm: true,
        gameplayRes: { gameplay: { encounter_access: { mode: 'sandbox' } } },
      },
      global: { stubs: { teleport: true } },
    })

    await new Promise(r => setTimeout(r, 0))
    const planBtn = wrapper.findAll('button').find(b => b.text().length > 0 && b.html().includes('lucide-sparkles'))
    expect(planBtn).toBeTruthy()
    await planBtn!.trigger('click')
    await new Promise(r => setTimeout(r, 0))

    const startBtn = wrapper.findAll('button').find(b => b.html().includes('lucide-swords'))
    expect(startBtn).toBeTruthy()
    await startBtn!.trigger('click')
    await new Promise(r => setTimeout(r, 0))

    expect(prepareEncounterMap).toHaveBeenCalledWith('web|test|bot')
    const submitted = wrapper.emitted('submit')
    expect(submitted?.length).toBe(1)
    const payload = submitted![0][0] as Record<string, unknown>
    expect(payload.position_mode).toBe('grid')
    expect(payload.scene_ref).toBe('scene-auto-1')
    const enemies = payload.enemies as Array<Record<string, unknown>>
    expect(enemies[0].challenge_rating).toBe('1/4')
    expect(enemies[0].monster_ref).toBe('srd:goblin')
  })
})
