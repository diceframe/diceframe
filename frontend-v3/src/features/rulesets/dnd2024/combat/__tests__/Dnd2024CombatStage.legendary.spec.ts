import { beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent } from 'vue'
import CombatActionDock from '../CombatActionDock.vue'
import Dnd2024CombatStage from '../Dnd2024CombatStage.vue'
import { i18n } from '@/lib/i18n'

const WINDOW_ID = 'legendary-window:player:gm:0:1'
const ACTORS = [
  {
    actor_id: 'player:gm', name: 'Arden', kind: 'player', side: 'party',
    hp: 12, max_hp: 12, spatial_position: { x: 0, y: 0 },
  },
  {
    actor_id: 'enemy:dragon-1', name: 'Adult Black Dragon', kind: 'enemy', side: 'enemy',
    hp: 60, max_hp: 60, spatial_position: { x: 2, y: 0 },
  },
]

const GridBoardStub = defineComponent({
  name: 'GridBoardStub',
  props: {
    board: { type: Object, default: null },
    placement: { type: Object, default: null },
    previewAffected: { type: Array, default: () => [] },
  },
  emits: ['pick-cell', 'choose-cell', 'select-token'],
  template: '<div data-testid="grid-board-stub" />',
})

function attackRow(overrides: Record<string, unknown> = {}) {
  return {
    type: 'legendary_action',
    expected_version: 5,
    window_id: WINDOW_ID,
    actor_id: 'enemy:dragon-1',
    actor_name: 'Adult Black Dragon',
    option_id: 'pounce',
    label: 'Pounce',
    cost: 1,
    available: true,
    blocked_reason: '',
    uses_left: 3,
    effect_kind: 'attack',
    targets: ACTORS,
    attack_ids: ['rend-0'],
    ...overrides,
  }
}

function spellRow(overrides: Record<string, unknown> = {}) {
  return attackRow({
    option_id: 'cast',
    label: 'Spellcasting',
    effect_kind: 'spellcasting',
    attack_ids: undefined,
    spell: 'fireball',
    spell_ref: 'spell:fireball',
    spell_id: 'fireball',
    mode: 'area',
    shape: 'sphere',
    origin_mode: 'center',
    area_aim: 'point',
    size_ft: 20,
    target_side: 'enemy',
    target_count: 1,
    repeat_targets: false,
    ...overrides,
  })
}

function skipRow() {
  return {
    type: 'legendary_action.skip',
    expected_version: 5,
    window_id: WINDOW_ID,
    label_key: 'combatLegendarySkip',
  }
}

function gameplayRes(actions: Record<string, unknown>[], positionMode = 'grid') {
  return {
    gameplay: {
      state_version: 5,
      combat: {
        status: 'active',
        position_mode: positionMode,
        round: 1,
        current_actor_id: 'player:gm',
        board: positionMode === 'grid'
          ? { id: 'scene:test-hall', width: 6, height: 6, cell_size: 5 }
          : null,
        actors: ACTORS,
        initiative: ['player:gm', 'enemy:dragon-1'],
        economy: { action: true, bonus_action: true, reaction: true, movement: 30 },
      },
      available_actions: actions,
      recent_combat_events: [],
    },
  }
}

function mountStage(
  actions: Record<string, unknown>[],
  options: { isGm?: boolean; positionMode?: string } = {},
) {
  return mount(Dnd2024CombatStage, {
    props: {
      gameKey: '',
      actorId: 'player:gm',
      isGm: options.isGm ?? true,
      gameplayRes: gameplayRes(actions, options.positionMode ?? 'grid') as never,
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

describe('Dnd2024CombatStage legendary action window', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('shows the window only for the GM and routes skip through submit', async () => {
    const gm = mountStage([attackRow(), skipRow()])
    await flushPromises()
    expect(gm.find('[data-testid="legendary-action-window"]').exists()).toBe(true)
    expect(gm.find('[data-testid="legendary-skip"]').exists()).toBe(true)

    await gm.find('[data-testid="legendary-skip"]').trigger('click')
    expect(gm.emitted('submit')?.at(-1)?.[0]).toEqual({
      type: 'legendary_action.skip', window_id: WINDOW_ID,
    })

    const nonGm = mountStage([attackRow(), skipRow()], { isGm: false })
    await flushPromises()
    expect(nonGm.find('[data-testid="legendary-action-window"]').exists()).toBe(false)
    expect(nonGm.find('[data-testid="legendary-skip"]').exists()).toBe(false)

    const idle = mountStage([])
    await flushPromises()
    expect(idle.find('[data-testid="legendary-action-window"]').exists()).toBe(false)
  })

  it('routes an attack displacement landing through the grid pick flow', async () => {
    const wrapper = mountStage([
      attackRow({ displacement: { kind: 'move', fraction: 'half', provokes: true } }),
    ])
    await flushPromises()
    await wrapper
      .find('[data-testid="legendary-option"][data-option-id="pounce"]')
      .trigger('click')
    await flushPromises()

    const board = wrapper.findComponent(GridBoardStub)
    expect(board.exists()).toBe(true)
    expect(board.props('placement')).toMatchObject({
      armed: false, origin: null, overlay: null,
    })

    await wrapper.find('[data-testid="legendary-pick-cell"]').trigger('click')
    await flushPromises()
    expect(board.props('placement')).toMatchObject({ armed: true, overlay: null })

    board.vm.$emit('pick-cell', { x: 2, y: 3 }, false)
    await flushPromises()
    expect(wrapper.find('[data-testid="legendary-cell"]').text()).toContain('(2, 3)')

    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.at(-1)?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'pounce',
      attack_id: 'rend-0',
      target_id: 'player:gm',
      target_cell: { x: 2, y: 3 },
    })
  })

  it('still renders the skip control when only the skip row remains', async () => {
    const wrapper = mountStage([skipRow()])
    await flushPromises()
    expect(wrapper.find('[data-testid="legendary-action-window"]').exists()).toBe(true)
    await wrapper.find('[data-testid="legendary-skip"]').trigger('click')
    expect(wrapper.emitted('submit')?.at(-1)?.[0]).toEqual({
      type: 'legendary_action.skip', window_id: WINDOW_ID,
    })
  })

  it('aims a turned legendary area spell from the legendary creature token', async () => {
    const wrapper = mountStage([spellRow({
      option_id: 'breath', label: 'Cone Breath',
      mode: 'area', shape: 'cone', origin_mode: 'self', area_aim: 'angle',
      size_ft: 15, length_ft: 15, width_ft: 15, target_side: 'enemy',
    })])
    await flushPromises()
    await wrapper
      .find('[data-testid="legendary-option"][data-option-id="breath"]')
      .trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="combat-spell-place"]').trigger('click')
    await flushPromises()
    const board = wrapper.findComponent(GridBoardStub)
    board.vm.$emit('pick-cell', { x: 2, y: 3 }, false)
    await flushPromises()
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    const payload = wrapper.emitted('submit')?.at(-1)?.[0] as Record<string, unknown>
    expect(payload).toMatchObject({
      type: 'legendary_action',
      option_id: 'breath',
      direction_deg: 90,
    })
  })

  it('aims a turned legendary area spell from the legendary creature token even with stale castOriginId', async () => {
    const wrapper = mountStage([])
    await flushPromises()
    const dock = wrapper.findComponent(CombatActionDock)
    dock.vm.$emit('update:castOriginId', 'player:gm')
    await flushPromises()

    await wrapper.setProps({
      gameplayRes: gameplayRes([spellRow({
        option_id: 'breath', label: 'Cone Breath',
        mode: 'area', shape: 'cone', origin_mode: 'self', area_aim: 'angle',
        size_ft: 15, length_ft: 15, width_ft: 15, target_side: 'enemy',
      })]) as never,
    })
    await flushPromises()
    await wrapper
      .find('[data-testid="legendary-option"][data-option-id="breath"]')
      .trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="combat-spell-place"]').trigger('click')
    await flushPromises()
    const board = wrapper.findComponent(GridBoardStub)
    board.vm.$emit('pick-cell', { x: 2, y: 3 }, false)
    await flushPromises()
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    const payload = wrapper.emitted('submit')?.at(-1)?.[0] as Record<string, unknown>
    expect(payload).toMatchObject({
      type: 'legendary_action',
      option_id: 'breath',
      direction_deg: 90,
    })
  })

  it('routes a legendary area spell placeable into the grid and submits area_origin', async () => {
    const wrapper = mountStage([spellRow()])
    await flushPromises()
    await wrapper
      .find('[data-testid="legendary-option"][data-option-id="cast"]')
      .trigger('click')
    await flushPromises()

    const board = wrapper.findComponent(GridBoardStub)
    expect(wrapper.find('[data-testid="combat-spell-place"]').exists()).toBe(true)
    expect(board.props('placement')).toMatchObject({
      armed: false, origin: null, overlay: null,
    })

    await wrapper.find('[data-testid="combat-spell-place"]').trigger('click')
    await flushPromises()
    expect(board.props('placement')).toMatchObject({ armed: true })

    board.vm.$emit('pick-cell', { x: 2, y: 2 }, false)
    await flushPromises()
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    const payload = wrapper.emitted('submit')?.at(-1)?.[0] as Record<string, unknown>
    expect(payload).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'cast',
      area_origin: { x: 2.5, y: 2.5 },
    })
  })
})
