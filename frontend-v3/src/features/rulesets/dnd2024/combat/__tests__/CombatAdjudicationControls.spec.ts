import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import CombatAdjudicationsPanel from '../CombatAdjudicationsPanel.vue'

const actors = [{ actor_id: 'player:u1', name: 'Hero' }, { actor_id: 'enemy:keeper-1', name: 'Keeper' }]
const doorWalls = [{ id: 'wall_door_1' }]

beforeEach(() => {
  setActivePinia(createPinia())
})

describe('CombatAdjudicationControls', () => {
  it('submits authoritative cover, door and surface intents with expected_version', async () => {
    const wrapper = mount(CombatAdjudicationsPanel, {
      props: { adjudications: [], isGm: true, actors, doorWalls, stateVersion: 7 },
    })
    await wrapper.findAll('button').find(btn => btn.text().includes('Apply ruling'))?.trigger('click')
    expect(wrapper.emitted('submit')).toBeTruthy()
    expect(wrapper.emitted('submit')?.[0][0]).toMatchObject({ type: 'combat.set_cover', expected_version: 7 })
    wrapper.unmount()
  })

  it('fails closed when no authoritative target or wall exists', async () => {
    const wrapper = mount(CombatAdjudicationsPanel, {
      props: { adjudications: [], isGm: true, actors: [], doorWalls: [], stateVersion: 7 },
    })
    await wrapper.findAll('button').find(btn => btn.text().includes('Apply ruling'))?.trigger('click')
    expect(wrapper.emitted('submit')).toBeUndefined()
    wrapper.unmount()
  })

  it('does not render GM adjudication controls for players', () => {
    const wrapper = mount(CombatAdjudicationsPanel, {
      props: { adjudications: [], isGm: false, actors, doorWalls, stateVersion: 7 },
    })
    expect(wrapper.find('[data-testid="combat-adjudication-controls"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
