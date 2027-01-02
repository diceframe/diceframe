import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '@/api/client'
import CombatEncounterContextPanel from '../CombatEncounterContextPanel.vue'

vi.mock('@/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/client')>()
  return { ...actual, api: vi.fn() }
})

const gameplayRes = {
  gameplay: {
    combat: {
      actors: [{ actor_id: 'enemy:keeper-1', name: 'Keeper Marrow', hp: 9, max_hp: 30, armor_class: 14, conditions: ['covered'] }],
      enemies: [{ id: 'keeper-1', name: 'Keeper Marrow', ref: 'npc:keeper_marrow' }],
      stat_blocks: {
        'enemy:keeper-1': {
          traits: ['PARRY_SENTINEL'], attacks: ['STAFF_SENTINEL'], actions: ['MULTIATTACK_SENTINEL'], reactions: [],
        },
      },
    },
  },
}

const graphProjection = {
  nodes: [{
    id: 'lighthouse_duel', name: 'Lighthouse Duel', gm_notes: 'TACTIC_SENTINEL',
    description: 'Duel', source_refs: ['source_block:keeper_truth'],
    on_complete: [{ type: 'world_op' }],
  }],
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

describe('CombatEncounterContextPanel', () => {
  it('shows GM stat block text, live values and encounter resolution with dossier link', async () => {
    vi.mocked(api).mockResolvedValue({ ok: true, ref: 'npc:keeper_marrow', name: 'Keeper Marrow' })
    const wrapper = mount(CombatEncounterContextPanel, {
      props: {
        gameplayRes, isGm: true, selectedActorId: 'enemy:keeper-1',
        gameKey: 'web|g', runId: 'run-1', graphProjection, focusedNodeId: 'lighthouse_duel',
      },
    })
    expect(wrapper.text()).toContain('PARRY_SENTINEL')
    expect(wrapper.text()).toContain('MULTIATTACK_SENTINEL')
    expect(wrapper.text()).toContain('TACTIC_SENTINEL')
    expect(wrapper.text()).toContain('source_block:keeper_truth')
    expect(wrapper.text()).toContain('world_op')
    await wrapper.findAll('button').find(btn => btn.text().includes('Open full dossier'))?.trigger('click')
    await flushPromises()
    expect(String(vi.mocked(api).mock.calls[0][0])).toContain('/gm/actor?run_id=run-1&ref=npc%3Akeeper_marrow')
    wrapper.unmount()
  })

  it('returns explicit empty states for missing stat block or player viewer', () => {
    const empty = mount(CombatEncounterContextPanel, {
      props: { gameplayRes: { gameplay: { combat: { actors: [], enemies: [], stat_blocks: {} } } }, isGm: true },
    })
    expect(empty.text()).toContain('Select a unit to inspect.')
    empty.unmount()

    const player = mount(CombatEncounterContextPanel, {
      props: { gameplayRes, isGm: false, selectedActorId: 'enemy:keeper-1' },
    })
    expect(player.find('[data-testid="combat-encounter-context"]').exists()).toBe(false)
    player.unmount()
  })
})
