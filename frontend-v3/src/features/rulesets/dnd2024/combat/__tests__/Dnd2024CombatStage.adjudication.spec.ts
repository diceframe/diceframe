import { describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent } from 'vue'
import Dnd2024CombatStage from '../Dnd2024CombatStage.vue'
import FieldAdjudications from '../../field/FieldAdjudications.vue'

const ACTORS = [
  { actor_id: 'player:gm', name: 'Arden', kind: 'player', side: 'party', hp: 12, max_hp: 12 },
  { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', side: 'enemy', hp: 7, max_hp: 7 },
]

const GridBoardStub = defineComponent({
  name: 'GridBoardStub',
  props: {
    board: { type: Object, default: null },
    placement: { type: Object, default: null },
    previewAffected: { type: Array, default: () => [] },
  },
  template: '<div data-testid="grid-board-stub" />',
})

const PENDING = {
  adjudication_id: 'sa_1',
  status: 'pending',
  actor_id: 'player:gm',
  spell_ref: 'spell:detect_magic',
  spell_name: 'Detect Magic',
  level: 1,
  slot_level: 1,
  ritual: false,
  target_ids: [],
  declarations: [],
  auto_facts: [],
  created_at_minute: 1,
  description: 'For the duration, you sense the presence of magic.',
  hint: 'Tell the caster what magic is visible.',
  material_check: 'ok',
  actions: { resolve: { type: 'spell.adjudication.resolve', adjudication_id: 'sa_1' } },
}

function mountStage() {
  return mount(Dnd2024CombatStage, {
    props: {
      gameKey: '',
      actorId: 'player:gm',
      isGm: true,
      gameplayRes: {
        gameplay: {
          state_version: 3,
          adjudications: [PENDING],
          combat: {
            status: 'active',
            position_mode: 'grid',
            round: 1,
            current_actor_id: 'player:gm',
            board: { width: 6, height: 6, cell_size: 5 },
            actors: ACTORS,
            initiative: ['player:gm', 'enemy:goblin-1'],
            economy: { action: true, bonus_action: true, reaction: true, movement: 30 },
          },
          available_actions: [],
          recent_combat_events: [],
        },
      } as never,
    },
    global: {
      plugins: [createPinia()],
      stubs: {
        GridCombatBoard: GridBoardStub,
        CombatTheaterArena: true,
        CombatInitiativeStrip: true,
        CombatTargetContextCard: true,
        CombatDecisionBanner: true,
      },
    },
  })
}

describe('Dnd2024CombatStage spell adjudications', () => {
  it('shows the GM pending adjudication and submits a free-text reply', async () => {
    const wrapper = mountStage()
    await flushPromises()
    const panel = wrapper.findComponent(FieldAdjudications)
    expect(panel.exists()).toBe(true)
    expect(wrapper.find('[data-testid="adjudication-gm-card"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Detect Magic')

    await wrapper.find('[data-testid="adjudication-answer-sa_1"]').setValue('A faint abjuration aura.')
    await wrapper.find('[data-testid="adjudication-submit-sa_1"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'spell.adjudication.resolve',
      adjudication_id: 'sa_1',
      text: 'A faint abjuration aura.',
    })
    wrapper.unmount()
  })
})
