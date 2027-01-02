import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { i18n } from '@/lib/i18n'
import CombatActionHand from '../CombatActionHand.vue'
import type { BattleToken } from '../battleView'
import type { GridCombat } from '../useGridCombat'
import type { RulesetCombatAction, RulesetCombatActor } from '@/features/rulesets/contracts/playContract'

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

const TARGETS: RulesetCombatActor[] = [
  { actor_id: 'enemy:1', name: 'Goblin', kind: 'enemy', hp: 7, max_hp: 7 },
  { actor_id: 'enemy:2', name: 'Archer', kind: 'enemy', hp: 11, max_hp: 11 },
]

const TOKENS: BattleToken[] = [
  {
    id: 'player:1',
    name: 'Hero',
    side: 'ally',
    hp: 20,
    maxHp: 20,
    hpRatio: 1,
    tempHp: 0,
    conditions: [],
    coord: { x: 0, y: 0 },
    isCurrent: true,
    isDefeated: false,
    isDying: false,
    isOwn: true,
    zoneIds: [],
  },
  {
    id: 'enemy:1',
    name: 'Goblin',
    side: 'enemy',
    hp: 7,
    maxHp: 7,
    hpRatio: 1,
    tempHp: 0,
    conditions: [],
    coord: { x: 1, y: 0 },
    isCurrent: false,
    isDefeated: false,
    isDying: false,
    isOwn: false,
    zoneIds: [],
  },
  {
    id: 'enemy:2',
    name: 'Archer',
    side: 'enemy',
    hp: 11,
    maxHp: 11,
    hpRatio: 1,
    tempHp: 0,
    conditions: [],
    coord: { x: 6, y: 0 },
    isCurrent: false,
    isDefeated: false,
    isDying: false,
    isOwn: false,
    zoneIds: [],
  },
]

function mountHand(actions: RulesetCombatAction[], overrides: Partial<{ targetId: string; distanceToTarget: number }> = {}) {
  return mount(CombatActionHand, {
    global: { plugins: [i18n] },
    props: {
      gameKey: 'g1',
      stateVersion: 1,
      actions,
      currentActor: { actor_id: 'player:1', name: 'Hero', kind: 'player', hp: 20, max_hp: 20 },
      economy: { action: true, bonus_action: true, reaction: true, movement: 30 },
      tokens: TOKENS,
      grid: stubGrid(),
      targetId: overrides.targetId ?? 'enemy:1',
      distanceToTarget: overrides.distanceToTarget ?? 5,
      attackTargets: TARGETS,
      familiarTargets: TARGETS,
      specialActions: actions.filter(a => ['escape', 'detach', 'swallow_escape', 'swallow', 'stabilize', 'land_aid', 'multiattack', 'save_action', 'form.change'].includes(String(a.type))),
      capabilityActions: actions.filter(a => a.type === 'class_capability' || a.type === 'capability'),
      tab: 'attack',
      spellRef: '',
      castOriginId: '',
      moveDistance: 15,
    },
  })
}

describe('CombatActionHand', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('opens aim bar with target chips, syncs targetId, shows range status, and stages weapon attack', async () => {
    const actions: RulesetCombatAction[] = [
      {
        type: 'attack',
        actor_id: 'player:1',
        weapons: [
          {
            weapon_ref: 'w:dagger',
            name: 'Dagger',
            damage: '1d4+3',
            attack_bonus: 5,
            range: 20,
            long_range: 60,
          },
        ],
        targets: TARGETS,
      },
      { type: 'end_turn', actor_id: 'player:1' },
    ]

    const wrapper = mountHand(actions)
    await wrapper.get('[data-testid="hand-card-weapon:w:dagger"]').trigger('click')
    expect(wrapper.find('[data-testid="hand-aim-bar"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="hand-aim-range-status"]').text()).toContain('命中范围内')

    await wrapper.get('[data-testid="hand-target-chip-enemy:2"]').trigger('click')
    expect(wrapper.emitted('update:targetId')?.[0]).toEqual(['enemy:2'])
    await wrapper.setProps({ targetId: 'enemy:2', distanceToTarget: 30 })
    expect(wrapper.get('[data-testid="hand-aim-range-status"]').text()).toContain('长射程劣势')

    await wrapper.get('[data-testid="hand-commit-btn"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'attack',
      actor_id: 'player:1',
      target_id: 'enemy:2',
      weapon_ref: 'w:dagger',
    })
  })

  it('emits end_turn directly when clicking the end turn card', async () => {
    const wrapper = mountHand([{ type: 'end_turn', actor_id: 'player:1' }])
    await wrapper.get('[data-testid="hand-card-end_turn"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({ type: 'end_turn', actor_id: 'player:1' })
  })

  it('shows unavailable reason in aim bar when clicking a disabled card', async () => {
    const wrapper = mountHand([
      { type: 'hide', actor_id: 'player:1', available: false, unavailable_reason: 'No cover' },
    ])
    const card = wrapper.get('[data-testid="hand-card-basic:hide:0"]')
    expect(card.attributes('aria-disabled')).toBe('true')
    await card.trigger('click')
    expect(wrapper.get('[data-testid="hand-aim-disabled-reason"]').text()).toContain('No cover')
    expect(wrapper.get('[data-testid="combat-simple-hide"]').attributes('disabled')).toBeDefined()
  })

  it('renders urgent card first and stages simple action on confirm', async () => {
    const wrapper = mountHand([
      { type: 'dash', actor_id: 'player:1' },
      { type: 'stand_up', actor_id: 'player:1', cost: 'movement', movement_cost: 15 },
    ])
    const cards = wrapper.findAll('[data-card-id]')
    expect(cards[0]!.attributes('data-card-kind')).toBe('simple')
    expect(cards[0]!.attributes('data-card-id')).toContain('urgent:stand_up')

    await cards[0]!.trigger('click')
    await wrapper.get('[data-testid="combat-simple-stand_up"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'stand_up',
      actor_id: 'player:1',
    })
  })

  it('keeps bonus-action dash action_id intact in card hand view', async () => {
    const wrapper = mountHand([
      { type: 'dash', actor_id: 'player:1' },
      { type: 'dash', actor_id: 'player:1', cost: 'bonus_action', action_id: 'cunning_action' },
    ])
    const bonusCard = wrapper.get('[data-testid="hand-card-basic:dash:cunning_action"]')
    await bonusCard.trigger('click')
    await wrapper.get('[data-testid="combat-simple-dash-bonus"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'dash',
      actor_id: 'player:1',
      action_id: 'cunning_action',
    })
  })

  it('filters familiar attack target chips by range and stages familiar_attack', async () => {
    const familiarAction: RulesetCombatAction = {
      type: 'familiar_attack',
      actor_id: 'player:1',
      familiar: { actor_id: 'summon:imp', name: 'Imp', hp: 21, max_hp: 21 },
      attacks: [{ id: 'sting-0', name: 'Sting', damage: '1d6+3', range: 5, long_range: 5 }],
      targets: [
        { actor_id: 'enemy:1', name: 'Goblin', hp: 7, max_hp: 7, distance_ft: 5 },
        { actor_id: 'enemy:2', name: 'Archer', hp: 11, max_hp: 11, distance_ft: 30 },
      ],
    }
    const wrapper = mountHand([familiarAction], { targetId: 'enemy:1', distanceToTarget: 5 })
    await wrapper.get('[data-testid="hand-card-familiar:sting-0"]').trigger('click')
    expect(wrapper.get('[data-testid="familiar-attack-summary"]').text()).toContain('Imp')
    expect(wrapper.get('[data-testid="hand-target-chip-enemy:2"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-testid="hand-commit-btn"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'familiar_attack',
      actor_id: 'player:1',
      target_id: 'enemy:1',
      attack_id: 'sting-0',
    })
  })

  it('renders category ribbon, hit bonus, floating aim glass, and back-to-hand toggle', async () => {
    const actions: RulesetCombatAction[] = [
      {
        type: 'attack',
        actor_id: 'player:1',
        weapons: [
          {
            weapon_ref: 'w:blade',
            name: 'Longsword',
            damage: '1d8+3',
            attack_bonus: 5,
            range: 5,
          },
        ],
        targets: TARGETS,
      },
    ]
    const wrapper = mount(CombatActionHand, {
      global: { plugins: [i18n] },
      props: {
        gameKey: 'g1',
        stateVersion: 1,
        actions,
        currentActor: { actor_id: 'player:1', name: 'Hero', kind: 'player', hp: 20, max_hp: 20 },
        economy: { action: true, bonus_action: true, reaction: true, movement: 30 },
        tokens: TOKENS,
        grid: stubGrid(),
        targetId: 'enemy:1',
        distanceToTarget: 5,
        floating: true,
        attackTargets: TARGETS,
        familiarTargets: TARGETS,
        specialActions: [],
        capabilityActions: [],
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
        moveDistance: 15,
      },
    })

    const card = wrapper.get('[data-testid="hand-card-weapon:w:blade"]')
    expect(card.text()).toContain('攻击')
    expect(card.text()).toContain('1d8+3')
    expect(card.text()).toContain('命中 +5')
    expect(wrapper.get('[data-testid="hand-card-row"]').classes()).toContain('is-floating')

    await card.trigger('click')
    expect(wrapper.get('[data-testid="hand-aim-bar"]').classes()).toContain('df-liquid-glass')
    await wrapper.get('[data-testid="hand-aim-back"]').trigger('click')
    expect(wrapper.find('[data-testid="hand-aim-bar"]').exists()).toBe(false)
  })

  it('uses compact horizontal strip classes when mounted in split-pane compact mode', () => {
    const wrapper = mount(CombatActionHand, {
      global: { plugins: [i18n] },
      props: {
        gameKey: 'g1',
        stateVersion: 1,
        actions: [{ type: 'dash', actor_id: 'player:1' }, { type: 'end_turn', actor_id: 'player:1' }],
        currentActor: { actor_id: 'player:1', name: 'Hero', kind: 'player', hp: 20, max_hp: 20 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: TOKENS,
        grid: stubGrid(),
        targetId: 'enemy:1',
        distanceToTarget: 5,
        compact: true,
        attackTargets: TARGETS,
        familiarTargets: TARGETS,
        specialActions: [],
        capabilityActions: [],
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
        moveDistance: 15,
      },
    })

    const row = wrapper.get('[data-testid="hand-card-row"]')
    expect(row.classes()).toContain('is-compact')
    expect(row.classes()).toContain('overflow-x-auto')
    expect(wrapper.find('.hand-card-slot.is-compact').exists()).toBe(true)
  })
})
