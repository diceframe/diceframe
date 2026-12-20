import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import CombatActionDock from '../CombatActionDock.vue'
import type { GridCombat } from '../useGridCombat'

function stubGrid(): GridCombat {
  return reactive({
    isGrid: false,
    board: null,
    cellSize: 5,
    diagonalRule: {},
    selectedCell: null,
    reachable: new Set<string>(),
    canMove: false,
    placementArmed: false,
    canPlace: false,
    originPoint: null,
    overlay: null,
    rangeCells: null,
    rangeGates: false,
    chooseCell: () => {},
    chooseOrigin: () => {},
    stageMove: () => {},
    clearSelection: () => {},
  }) as unknown as GridCombat
}

describe('CombatActionDock', () => {
  it('hides empty tab controls and shows waiting banner when no actions are available', () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 3,
        actions: [],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: 'enemy:1',
        distanceToTarget: 15,
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
      },
    })

    expect(wrapper.find('[data-testid="combat-dock-waiting"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Hero')
    expect(wrapper.text()).toContain('30')
  })

  it('renders attack tab and emits end_turn when turn actions are present', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 4,
        actions: [
          { type: 'attack', actor_id: 'player:u1', weapons: [], targets: [] },
          { type: 'end_turn', actor_id: 'player:u1' },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: false, movement: 20 },
        tokens: [],
        grid: stubGrid(),
        targetId: 'enemy:1',
        distanceToTarget: 5,
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
      },
    })

    expect(wrapper.find('[data-testid="combat-dock-waiting"]').exists()).toBe(false)
    const buttons = wrapper.findAll('button')
    const endBtn = buttons.find(b => b.text().includes('结束回合') || b.text().includes('End Turn'))
    expect(endBtn).toBeTruthy()
    await endBtn!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({ type: 'end_turn', actor_id: 'player:u1' })
  })
})
