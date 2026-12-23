import { describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent } from 'vue'
import CombatActionDock from '../CombatActionDock.vue'
import Dnd2024CombatStage from '../Dnd2024CombatStage.vue'

const ACTORS = [
  { actor_id: 'player:gm', name: 'Arden', kind: 'player', side: 'party', hp: 12, max_hp: 12 },
  { actor_id: 'enemy:wyrmling-1', name: 'Wyrmling', kind: 'enemy', side: 'enemy', hp: 60, max_hp: 60 },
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

function enemySpellcastingAction() {
  return {
    type: 'spellcasting',
    label: 'Spellcasting',
    actor_id: 'enemy:wyrmling-1',
    action_id: 'spellcasting',
    cost: 'action',
    save_dc: 13,
    targets: ACTORS,
    spells: [{
      spell_ref: 'spell:fireball',
      spell_id: 'fireball',
      name: 'Fireball',
      level: 3,
      slot_level: 3,
      available: true,
      blocked_reason: '',
      usage: { per_day: 1 },
      remaining: 1,
      mode: 'area',
      shape: 'sphere',
      origin_mode: 'center',
      area_aim: 'point',
      size_ft: 20,
      target_side: 'enemy',
      target_count: 1,
      repeat_targets: false,
      range: 150,
    }],
  }
}

function playerCastAction() {
  return {
    type: 'cast_spell',
    actor_id: 'player:gm',
    targets: ACTORS,
    spells: [{
      spell_ref: 'spell:fireball',
      name: 'Fireball',
      level: 3,
      mode: 'area',
      shape: 'sphere',
      origin_mode: 'center',
      area_aim: 'point',
      size_ft: 20,
      target_side: 'enemy',
      target_count: 1,
      available_slot_levels: [3],
    }],
  }
}

function gameplayRes(actions: Record<string, unknown>[]) {
  return {
    gameplay: {
      state_version: 3,
      combat: {
        status: 'active',
        position_mode: 'grid',
        round: 1,
        current_actor_id: 'enemy:wyrmling-1',
        board: { width: 6, height: 6, cell_size: 5 },
        actors: ACTORS,
        initiative: ['enemy:wyrmling-1', 'player:gm'],
        economy: { action: true, bonus_action: true, reaction: true, movement: 30 },
      },
      available_actions: actions,
      recent_combat_events: [],
    },
  }
}

function mountStage(actions: Record<string, unknown>[]) {
  return mount(Dnd2024CombatStage, {
    props: {
      gameKey: '',
      actorId: 'player:gm',
      isGm: true,
      gameplayRes: gameplayRes(actions) as never,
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

describe('Dnd2024CombatStage enemy spellcasting integration', () => {
  it('routes the enemy area placeable into the grid and clears it on tab change', async () => {
    const wrapper = mountStage([enemySpellcastingAction()])
    await flushPromises()

    const board = wrapper.findComponent(GridBoardStub)
    expect(wrapper.find('[data-testid="enemy-spellcasting-pane"]').exists()).toBe(true)
    expect(board.props('placement')).toEqual({ armed: false, origin: null, overlay: null })

    await wrapper.find('[data-testid="combat-spell-place"]').trigger('click')
    await flushPromises()
    expect(board.props('placement')).toMatchObject({ armed: true })

    board.vm.$emit('pick-cell', { x: 2, y: 2 }, false)
    await flushPromises()
    expect(board.props('placement')).toMatchObject({ origin: { x: 2.5, y: 2.5 } })

    const dock = wrapper.findComponent(CombatActionDock)
    dock.vm.$emit('update:tab', 'attack')
    await flushPromises()
    expect(board.props('placement')).toBeNull()
  })

  it('clears stale origin and preview highlights when switching between enemy and spell tabs', async () => {
    const wrapper = mountStage([enemySpellcastingAction(), playerCastAction()])
    await flushPromises()

    const board = wrapper.findComponent(GridBoardStub)
    const dock = wrapper.findComponent(CombatActionDock)

    // Entering the enemy tab from the player spell tab clears stale preview ids.
    dock.vm.$emit('preview-affected', ['enemy:acolyte'])
    await flushPromises()
    expect(board.props('previewAffected')).toEqual(['enemy:acolyte'])

    dock.vm.$emit('update:tab', 'enemy_spellcasting')
    await flushPromises()
    expect(board.props('previewAffected')).toEqual([])
    expect(board.props('placement')).toEqual({ armed: false, origin: null, overlay: null })

    await wrapper.find('[data-testid="combat-spell-place"]').trigger('click')
    await flushPromises()
    board.vm.$emit('pick-cell', { x: 2, y: 2 }, false)
    await flushPromises()
    expect(board.props('placement')).toMatchObject({ origin: { x: 2.5, y: 2.5 } })

    // Leaving the enemy tab for a player area-spell tab clears both the preview
    // ids and the old origin instead of reusing it for the new spell.
    dock.vm.$emit('preview-affected', ['enemy:acolyte'])
    await flushPromises()
    dock.vm.$emit('update:tab', 'spell')
    await flushPromises()
    expect(board.props('previewAffected')).toEqual([])
    expect(board.props('placement')).toEqual({ armed: false, origin: null, overlay: null })
  })
})
