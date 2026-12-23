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

  it('anchors a construct maneuver origin at the construct and lets the strike be omitted', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 5,
        actions: [
          {
            type: 'class_capability',
            actor_id: 'player:u1',
            capability_id: 'spell_construct:spell:spiritual_weapon',
            label: 'Spiritual Weapon',
            requires_target: true,
            optional_target: true,
            target_kind: 'position',
            origin_limit_ft: 20,
            origin_anchor_ft: 25,
            targets: [{ actor_id: 'enemy:1', name: 'Goblin', hp: 12 }],
            costs: [{ kind: 'bonus_action', name: 'bonus action', amount: 1 }],
          },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20, position: 5 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: '',
        distanceToTarget: 0,
        tab: 'feature',
        spellRef: '',
        castOriginId: '',
      },
    })

    const originInput = wrapper.find('input[type="number"]')
    expect((originInput.element as HTMLInputElement).value).toBe('25')

    await wrapper.findAll('button').at(-1)!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'class_capability',
      actor_id: 'player:u1',
      capability_id: 'spell_construct:spell:spiritual_weapon',
      origin: 25,
    })

    const targetSelect = wrapper.findAll('select')[1]!
    await targetSelect.setValue('enemy:1')
    await wrapper.findAll('button').at(-1)!.trigger('click')
    expect(wrapper.emitted('stage')?.[1]?.[0]).toEqual({
      type: 'class_capability',
      actor_id: 'player:u1',
      capability_id: 'spell_construct:spell:spiritual_weapon',
      target_id: 'enemy:1',
      origin: 25,
    })
  })

  it('refuses to stage a required-target capability without a target', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 5,
        actions: [
          {
            type: 'class_capability',
            actor_id: 'player:u1',
            capability_id: 'class:monk:flurry',
            label: 'Flurry of Blows',
            requires_target: true,
            target_kind: 'creature',
            targets: [{ actor_id: 'enemy:1', name: 'Goblin', hp: 12 }],
            costs: [{ kind: 'bonus_action', name: 'bonus action', amount: 1 }],
          },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: '',
        distanceToTarget: 0,
        tab: 'feature',
        spellRef: '',
        castOriginId: '',
      },
    })

    await wrapper.findAll('button').at(-1)!.trigger('click')
    expect(wrapper.emitted('stage')).toBeUndefined()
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
