import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import CombatActionDock from '../CombatActionDock.vue'
import type { GridCombat } from '../useGridCombat'

async function switchToClassic(wrapper: ReturnType<typeof mount>): Promise<void> {
  const btn = wrapper.find('[data-df-segmented-option="classic"]')
  if (btn.exists()) await btn.trigger('click')
}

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
  beforeEach(() => {
    window.localStorage.clear()
  })
  afterEach(() => {
    window.localStorage.clear()
  })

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

    await switchToClassic(wrapper)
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

    await switchToClassic(wrapper)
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

  it('keeps bonus-action dash separate with action_id, disables unavailable simple actions, and emits end-combat for confirmation', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 4,
        isGm: true,
        actions: [
          { type: 'dash', actor_id: 'player:u1' },
          { type: 'dash', actor_id: 'player:u1', cost: 'bonus_action', action_id: 'cunning_action' },
          { type: 'hide', actor_id: 'player:u1', available: false, unavailable_reason: 'No cover' },
          { type: 'stand_up', actor_id: 'player:u1', movement_cost: 15, available: true },
          { type: 'combat.end' },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: false, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: 'enemy:1',
        distanceToTarget: 5,
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
      },
    })

    await switchToClassic(wrapper)
    const bonusDash = wrapper.find('[data-testid="combat-simple-dash-bonus"]')
    expect(bonusDash.exists()).toBe(true)
    await bonusDash.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'dash',
      actor_id: 'player:u1',
      action_id: 'cunning_action',
    })

    const hideBtn = wrapper.find('[data-testid="combat-simple-hide"]')
    expect(hideBtn.attributes('disabled')).toBeDefined()

    const standUpBtn = wrapper.find('[data-testid="combat-simple-stand_up"]')
    await standUpBtn.trigger('click')
    expect(wrapper.emitted('stage')?.[1]?.[0]).toEqual({
      type: 'stand_up',
      actor_id: 'player:u1',
    })

    await wrapper.find('[data-testid="combat-dock-end-battle"]').trigger('click')
    expect(wrapper.emitted('end-combat')).toHaveLength(1)
    expect(wrapper.emitted('stage')).toHaveLength(2)
  })

  it('stages Swallow and escape from the corpse from server action rows', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1', stateVersion: 4,
        actions: [
          { type: 'swallow_escape', actor_id: 'player:u1', cost: 'movement', available: true },
          { type: 'swallow', actor_id: 'enemy:1', action_id: 'swallow-0', cost: 'bonus_action',
            targets: [{ actor_id: 'player:u1', name: 'Hero' }] },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', side: 'party',
          hp: 18, max_hp: 20, position: 0 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [], grid: stubGrid(), targetId: '', distanceToTarget: 0,
        tab: 'special', spellRef: '', castOriginId: '',
      },
    })
    await switchToClassic(wrapper)
    const select = wrapper.get('#combat-special-action-select')
    const stage = wrapper.get('[data-testid="combat-special-stage-btn"]')
    await stage.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'swallow_escape', actor_id: 'player:u1',
    })

    await select.setValue('swallow:swallow-0')
    await stage.trigger('click')
    expect(wrapper.emitted('stage')?.[1]?.[0]).toEqual({
      type: 'swallow', actor_id: 'enemy:1', action_id: 'swallow-0', target_id: 'player:u1',
    })
    await wrapper.setProps({ actions: [
      { type: 'swallow_escape', actor_id: 'player:u1', cost: 'movement', available: false },
    ] })
    expect(stage.attributes('disabled')).toBeDefined()
  })

  it('stages escape, stabilize, land_aid, multiattack, save_action, and form.change from the special actions pane', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 4,
        actions: [
          { type: 'escape', actor_id: 'player:u1', condition: 'grappled', checks: [{ ability: 'str', skill: 'athletics' }], escape_dc: 13, available: true },
          { type: 'stabilize', actor_id: 'player:u1', targets: [{ actor_id: 'player:u2', name: 'Ally' }] },
          { type: 'land_aid', actor_id: 'player:u1', origin_limit_ft: 60, targets: [{ actor_id: 'enemy:1', name: 'Goblin', side: 'enemy', position: 10 }, { actor_id: 'player:u2', name: 'Ally', side: 'party', position: 10 }] },
          { type: 'multiattack', actor_id: 'enemy:1', action_id: 'multi', label: 'Multiattack', targets: [{ actor_id: 'player:u1', name: 'Hero' }], choice_ids: ['bite_claw'] },
          { type: 'save_action', actor_id: 'enemy:1', action_id: 'breath', label: 'Fire Breath', area: { shape: 'cone' }, targets: [{ actor_id: 'player:u1', name: 'Hero' }] },
          { type: 'form.change', actor_id: 'enemy:1', action_id: 'shapechange', label: 'Shapechange', current_form: 'wolf', forms: [{ id: 'wolf', size: 'medium' }, { id: 'bear', size: 'large' }] },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', side: 'party', hp: 18, max_hp: 20, position: 0 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: 'enemy:1',
        distanceToTarget: 10,
        tab: 'special',
        spellRef: '',
        castOriginId: '',
      },
    })

    const select = wrapper.find('#combat-special-action-select')
    expect(select.exists()).toBe(true)
    const stageBtn = wrapper.find('[data-testid="combat-special-stage-btn"]')

    // escape
    await stageBtn.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'escape', actor_id: 'player:u1', condition: 'grappled', check: 'str',
    })

    // stabilize
    await select.setValue('stabilize:1')
    await stageBtn.trigger('click')
    expect(wrapper.emitted('stage')?.[1]?.[0]).toEqual({
      type: 'stabilize', actor_id: 'player:u1', target_id: 'player:u2',
    })

    // multiattack
    await select.setValue('multiattack:multi')
    await stageBtn.trigger('click')
    expect(wrapper.emitted('stage')?.[2]?.[0]).toEqual({
      type: 'multiattack', actor_id: 'enemy:1', action_id: 'multi', target_id: 'player:u1', choice: 'bite_claw',
    })

    // save_action (area -> target_ids)
    await select.setValue('save_action:breath')
    await stageBtn.trigger('click')
    expect(wrapper.emitted('stage')?.[3]?.[0]).toEqual({
      type: 'save_action', actor_id: 'enemy:1', action_id: 'breath', target_ids: ['player:u1'],
    })

    // form.change (revert to true form -> null)
    await select.setValue('form.change:shapechange')
    await wrapper.find('#combat-form-change-select').setValue('__true_form__')
    await stageBtn.trigger('click')
    expect(wrapper.emitted('stage')?.[4]?.[0]).toEqual({
      type: 'form.change', actor_id: 'enemy:1', action_id: 'shapechange', form_id: null,
    })
  })

  it('defaults to card hand view and persists switching to classic bar in localStorage', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 4,
        actions: [
          { type: 'dash', actor_id: 'player:u1' },
          { type: 'end_turn', actor_id: 'player:u1' },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: '',
        distanceToTarget: 0,
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
      },
    })

    expect(wrapper.find('[data-testid="combat-action-hand"]').exists()).toBe(true)
    await switchToClassic(wrapper)
    expect(wrapper.find('[data-testid="combat-action-hand"]').exists()).toBe(false)
    expect(window.localStorage.getItem('diceframe.combat.dockMode')).toBe('classic')
  })

  it('uses transparent floating layout in fullscreen cards mode and toggles hand collapse', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1',
        stateVersion: 4,
        fullscreen: true,
        actions: [
          { type: 'dash', actor_id: 'player:u1' },
          { type: 'end_turn', actor_id: 'player:u1' },
        ],
        currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: true, reaction: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: '',
        distanceToTarget: 0,
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
      },
    })

    const dock = wrapper.get('[data-testid="combat-action-dock"]')
    expect(dock.classes()).toContain('bg-transparent')
    expect(dock.classes()).toContain('border-0')
    expect(wrapper.find('[data-testid="combat-action-hand"]').isVisible()).toBe(true)

    const foldBtn = wrapper.get('[data-testid="combat-hand-fold-toggle"]')
    expect(foldBtn.attributes('aria-expanded')).toBe('true')
    await foldBtn.trigger('click')
    expect(foldBtn.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('[data-testid="combat-action-hand"]').attributes('style')).toContain('display: none')

    await switchToClassic(wrapper)
    expect(dock.classes()).not.toContain('bg-transparent')
    expect(wrapper.find('[data-testid="combat-hand-fold-toggle"]').exists()).toBe(false)
  })
})
