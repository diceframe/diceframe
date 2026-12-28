import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  availableActions: vi.fn(),
  submitIntent: vi.fn(),
  resolveDecision: vi.fn(),
  fetchMap: vi.fn(),
  toastError: vi.fn(),
}))

vi.mock('@/api/modules/rulesetGameplay', () => ({
  rulesetGameplayApi: {
    availableActions: mocks.availableActions,
    submitIntent: mocks.submitIntent,
    resolveDecision: mocks.resolveDecision,
    fetchActiveTacticalScene: vi.fn().mockResolvedValue({ ok: false }),
  },
}))

vi.mock('@/api/modules/map', () => ({
  mapApi: {
    fetchMap: mocks.fetchMap,
  },
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({ error: mocks.toastError, success: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

import Dnd2024FieldPanel from '../dnd2024/field/Dnd2024FieldPanel.vue'
import RulesetPlayDrawer from '../RulesetPlayDrawer.vue'
import GridCombatBoard from '../dnd2024/combat/GridCombatBoard.vue'
import { i18n, useAppLocale } from '@/lib/i18n'

describe('Field panel treasure & multi-actor capabilities, drawer decision recovery, and grid fog toggle', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useAppLocale().locale.value = 'en'
    mocks.availableActions.mockReset()
    mocks.submitIntent.mockReset()
    mocks.resolveDecision.mockReset()
    mocks.fetchMap.mockReset().mockResolvedValue({ locations: [{ id: 'loc-1', name: 'Old Road' }] })
    mocks.toastError.mockReset()
  })

  it('exposes treasure roller out-of-combat, displays rolled result, and isolates multi-actor capabilities for GM', async () => {
    mocks.availableActions.mockResolvedValue({
      gameplay: { state_version: 2 },
      available_actions: [
        {
          type: 'class_capability',
          actor_id: 'player:u1',
          capability_id: 'wild_shape',
          label: 'Wild Shape',
          targets: [{ actor_id: 'player:u1', name: 'Aria' }],
        },
        {
          type: 'class_capability',
          actor_id: 'player:u2',
          capability_id: 'wild_shape',
          label: 'Wild Shape',
          targets: [{ actor_id: 'player:u2', name: 'Borin' }],
        },
        {
          type: 'exploration.roll_treasure',
          actor_id: 'player:gm',
          tables: [{ table_ref: 'treasure:hoard_1', name: 'CR 0-4 Hoard' }],
        },
      ],
    })
    mocks.submitIntent.mockResolvedValueOnce({
      ok: true,
      events: [
        {
          type: 'dnd2024.treasure.rolled',
          result: { coins: { amount: 120, unit: 'gp' }, items: [{ item_ref: 'item:potion', label: 'Potion of Healing', quantity: 2 }] },
        },
      ],
    })

    const wrapper = mount(Dnd2024FieldPanel, {
      props: { gameKey: 'g1', actorId: 'u1', isGm: true },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    const actorSelect = wrapper.find('[data-testid="field-actor-select"]')
    expect(actorSelect.exists()).toBe(true)
    await actorSelect.setValue('player:u2')
    await flushPromises()
    expect((wrapper.find('[data-testid="field-capability-select"]').element as HTMLSelectElement).value).toBe('player:u2:wild_shape')

    const treasureSection = wrapper.find('[data-testid="gm-treasure-table"]')
    expect(treasureSection.exists()).toBe(true)
    await treasureSection.find('button').trigger('click')
    await flushPromises()

    expect(mocks.submitIntent).toHaveBeenCalledWith('g1', expect.objectContaining({
      type: 'exploration.roll_treasure',
      table_ref: 'treasure:hoard_1',
    }))
    expect(treasureSection.text()).toContain('120 gp')
    expect(treasureSection.text()).toContain('Potion of Healing ×2')
    wrapper.unmount()
  })

  it('passes map locations to SceneCard and refetches when resolveCombatDecision returns ok=false', async () => {
    mocks.availableActions.mockResolvedValue({
      gameplay: {
        state_version: 5,
        combat: { status: 'none' },
        scene: {
          id: 'road-ambush',
          occurrence_id: 'occ-1',
          premise: 'Shadows move in the brush.',
          at_ref: 'loc-1',
          remaining_minutes: 10,
          present: [],
        },
      },
      available_actions: [],
    })
    mocks.resolveDecision.mockResolvedValueOnce({ ok: false, error: 'Decision expired' })

    const wrapper = mount(RulesetPlayDrawer, {
      props: {
        open: false,
        gameKey: 'g1',
        ruleId: 'dnd2024_srd',
        players: [],
        activeUserId: 'gm1',
        isGm: true,
      },
      global: {
        plugins: [i18n],
        stubs: {
          DfModal: { props: ['open'], template: '<div v-if="open"><slot /></div>' },
        },
      },
    })
    await wrapper.setProps({ open: true })
    await flushPromises()

    expect(wrapper.find('[data-testid="scene-card"]').text()).toContain('Old Road')

    // Simulate failed decision resolution
    mocks.availableActions.mockClear()
    await (wrapper.vm as unknown as { resolveCombatDecision: (d: Record<string, unknown>, opt: string) => Promise<void> })
      .resolveCombatDecision({ decision_id: 'd1', kind: 'reaction' }, 'pass')
    await flushPromises()
    expect(mocks.toastError).toHaveBeenCalledWith('Decision expired')
    expect(mocks.availableActions).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('exposes the fog-of-war toggle only to the GM on GridCombatBoard', () => {
    const baseProps = {
      board: { width: 6, height: 6, cell_size: 5, visible_cells: ['0,0'] },
      tokens: [],
      movementRemaining: 30,
      targetId: '',
      selectableIds: [],
      selectedCell: null,
      reachable: new Set<string>(),
      canMove: false,
    }
    const playerBoard = mount(GridCombatBoard, {
      props: { ...baseProps, isGm: false },
      global: { plugins: [i18n] },
    })
    expect(playerBoard.find('[data-testid="grid-toggle-fog"]').exists()).toBe(false)
    playerBoard.unmount()

    const gmBoard = mount(GridCombatBoard, {
      props: { ...baseProps, isGm: true },
      global: { plugins: [i18n] },
    })
    expect(gmBoard.find('[data-testid="grid-toggle-fog"]').exists()).toBe(true)
    gmBoard.unmount()
  })
})
