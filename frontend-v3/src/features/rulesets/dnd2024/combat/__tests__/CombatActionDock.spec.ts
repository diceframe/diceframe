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


  it('aims a breath shape on the board and stages its direction without a target', async () => {
    const grid = reactive({
      ...stubGrid(),
      isGrid: true,
      canPlace: true,
      placingOrigin: false,
      originPoint: { x: 6, y: 8 },
      aimFrom: { x: 6, y: 10 },
      beginPlacement: () => {},
      clearPlacement: () => {},
    }) as unknown as GridCombat
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 5,
        actions: [
          {
            type: 'class_capability',
            actor_id: 'player:u1',
            capability_id: 'breath_weapon_red',
            label: 'Breath Weapon',
            requires_target: false,
            target_kind: 'none',
            costs: [{ kind: 'resource', name: 'Breath Weapon', amount: 1, current: 2, maximum: 2 }],
            payload: {
              kind: 'shape',
              field: 'shape',
              options: ['cone_15', 'line_30'],
              shapes: {
                cone_15: { shape: 'cone', size_ft: 15 },
                line_30: { shape: 'line', length_ft: 30, width_ft: 5 },
              },
            },
          },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid,
        targetId: '',
        distanceToTarget: 0,
        tab: 'feature',
        spellRef: '',
        castOriginId: '',
      },
    })

    expect(wrapper.find('[data-testid="combat-spell-place"]').exists()).toBe(true)
    expect(wrapper.emitted('capability-placeable')?.at(-1)?.[0]).toMatchObject({
      shape: 'cone', size_ft: 15, area_aim: 'angle',
    })

    const shapeSelect = wrapper.find('#combat-dock-capability-payload')
    await shapeSelect.setValue('line_30')
    expect(wrapper.emitted('capability-placeable')?.at(-1)?.[0]).toMatchObject({
      shape: 'line', length_ft: 30, width_ft: 5, area_aim: 'angle',
    })

    const execute = wrapper.findAll('button').at(-1)!
    await execute.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'class_capability',
      actor_id: 'player:u1',
      capability_id: 'breath_weapon_red',
      shape: 'line_30',
      direction_deg: -90,
    })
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
