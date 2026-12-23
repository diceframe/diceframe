import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import CombatActionDock from '../CombatActionDock.vue'
import EnemySpellcastingPane from '../EnemySpellcastingPane.vue'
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
    placingOrigin: false,
    originPoint: null,
    aimFrom: null,
    overlay: null,
    rangeCells: null,
    rangeGates: false,
    chooseCell: () => {},
    chooseOrigin: () => {},
    beginPlacement: () => {},
    clearPlacement: () => {},
    stageMove: () => {},
    clearSelection: () => {},
  }) as unknown as GridCombat
}

const TARGETS = [
  { actor_id: 'player:gm', name: 'Arden', kind: 'player', side: 'party', hp: 12, max_hp: 12 },
  { actor_id: 'enemy:wyrmling-1', name: 'Wyrmling', kind: 'enemy', side: 'enemy', hp: 60, max_hp: 60 },
]

function spellcastingAction(spells: Record<string, unknown>[]) {
  return {
    type: 'spellcasting',
    label: 'Spellcasting',
    actor_id: 'enemy:wyrmling-1',
    action_id: 'spellcasting',
    cost: 'action',
    save_dc: 13,
    targets: TARGETS,
    spells,
  } as unknown as import('../types').RulesetCombatAction
}

function holdMonster(overrides: Record<string, unknown> = {}) {
  return {
    spell_ref: 'spell:hold_monster',
    spell_id: 'hold_monster',
    name: 'Hold Monster',
    level: 5,
    slot_level: 5,
    available: true,
    blocked_reason: '',
    usage: { per_day: 1 },
    remaining: 1,
    mode: 'saving_throw',
    target_side: 'enemy',
    target_count: 1,
    repeat_targets: false,
    range: 90,
    ...overrides,
  }
}

describe('EnemySpellcastingPane', () => {
  it('renders frequencies and emits a spellcasting intent for the selected target', async () => {
    const wrapper = mount(EnemySpellcastingPane, {
      props: {
        stateVersion: 7,
        action: spellcastingAction([holdMonster()]),
        currentActor: TARGETS[1],
        tokens: [],
        grid: stubGrid(),
      },
    })

    expect(wrapper.text()).toContain('Hold Monster')
    expect(wrapper.text()).toContain('1 left')
    expect(wrapper.find('[data-testid="enemy-spellcasting-blocked"]').exists()).toBe(false)

    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')

    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'spellcasting',
      actor_id: 'enemy:wyrmling-1',
      action_id: 'spellcasting',
      spell_ref: 'spell:hold_monster',
      target_ids: ['player:gm'],
    })
  })

  it('shows unavailable spells as blocked and refuses to stage them', async () => {
    const wrapper = mount(EnemySpellcastingPane, {
      props: {
        stateVersion: 7,
        action: spellcastingAction([
          holdMonster(),
          {
            spell_ref: 'spell:light',
            spell_id: 'light',
            name: 'Light',
            level: 0,
            slot_level: 0,
            available: false,
            blocked_reason: 'not_automated',
            usage: null,
            remaining: null,
          },
        ]),
        currentActor: TARGETS[1],
        tokens: [],
        grid: stubGrid(),
      },
    })

    const options = wrapper.findAll('[data-testid="enemy-spellcasting-select"] option')
    expect(options.length).toBe(2)
    expect(options[1]!.attributes('disabled')).toBeDefined()

    // A pane whose only spell is blocked cannot cast.
    const blocked = mount(EnemySpellcastingPane, {
      props: {
        stateVersion: 7,
        action: spellcastingAction([
          {
            spell_ref: 'spell:light',
            spell_id: 'light',
            name: 'Light',
            level: 0,
            slot_level: 0,
            available: false,
            blocked_reason: 'not_automated',
            usage: null,
            remaining: null,
          },
        ]),
        currentActor: TARGETS[1],
        tokens: [],
        grid: stubGrid(),
      },
    })
    expect(blocked.find('[data-testid="enemy-spellcasting-blocked"]').text())
      .toContain('not implemented')
    expect(blocked.find('[data-testid="enemy-spellcasting-cast"]').attributes('disabled'))
      .toBeDefined()
  })

  it('omits target selection for self-scoped spells', async () => {
    const wrapper = mount(EnemySpellcastingPane, {
      props: {
        stateVersion: 7,
        action: spellcastingAction([holdMonster({
          spell_ref: 'spell:invisibility', spell_id: 'invisibility', name: 'Invisibility',
          level: 2, slot_level: 2, mode: 'buff', target_scope: 'self',
        })]),
        currentActor: TARGETS[1],
        tokens: [],
        grid: stubGrid(),
      },
    })
    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      type: 'spellcasting',
      spell_ref: 'spell:invisibility',
      target_ids: ['enemy:wyrmling-1'],
    })
  })
})

describe('CombatActionDock spellcasting tab', () => {
  it('shows the enemy spellcasting tab only when a spellcasting action exists', () => {
    const without = mount(CombatActionDock, {
      props: {
        gameKey: 'g1', stateVersion: 1, actions: [], currentActor: TARGETS[1],
        economy: { action: true }, tokens: [], grid: stubGrid(),
        targetId: '', distanceToTarget: 0, tab: 'attack', spellRef: '', castOriginId: '',
      },
    })
    expect(without.find('[data-testid="enemy-spellcasting-pane"]').exists()).toBe(false)

    const withCast = mount(CombatActionDock, {
      props: {
        gameKey: 'g1', stateVersion: 1,
        actions: [spellcastingAction([holdMonster()])],
        currentActor: TARGETS[1],
        economy: { action: true }, tokens: [], grid: stubGrid(),
        targetId: '', distanceToTarget: 0, tab: 'enemy_spellcasting',
        spellRef: '', castOriginId: '',
      },
    })
    expect(withCast.find('[data-testid="enemy-spellcasting-pane"]').exists()).toBe(true)
  })
})
