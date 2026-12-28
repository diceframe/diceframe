import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import CombatActionDock from '../CombatActionDock.vue'
import EnemySpellcastingPane from '../EnemySpellcastingPane.vue'
import SpellPlacementPanel from '../SpellPlacementPanel.vue'
import type { GridCombat } from '../useGridCombat'

function stubGrid(overrides: Record<string, unknown> = {}): GridCombat {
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
    ...overrides,
  }) as unknown as GridCombat
}

const TARGETS = [
  { actor_id: 'player:gm', name: 'Arden', kind: 'player', side: 'party', hp: 12, max_hp: 12 },
  { actor_id: 'player:dead', name: 'Fallen', kind: 'player', side: 'party', hp: 0, max_hp: 12, is_dead: true },
  { actor_id: 'player:rogue', name: 'Pip', kind: 'player', side: 'party', hp: 9, max_hp: 9 },
  { actor_id: 'enemy:wyrmling-1', name: 'Wyrmling', kind: 'enemy', side: 'enemy', hp: 60, max_hp: 60 },
  { actor_id: 'enemy:acolyte', name: 'Acolyte', kind: 'enemy', side: 'enemy', hp: 20, max_hp: 20 },
]

const CASTER = TARGETS[3]!

function spellcastingAction(
  spells: Record<string, unknown>[],
  overrides: Record<string, unknown> = {},
) {
  return {
    type: 'spellcasting',
    label: 'Spellcasting',
    actor_id: 'enemy:wyrmling-1',
    action_id: 'spellcasting',
    cost: 'action',
    save_dc: 13,
    targets: TARGETS,
    spells,
    ...overrides,
  } as unknown as import('@/features/rulesets/contracts/playContract').RulesetCombatAction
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

function fireball(overrides: Record<string, unknown> = {}) {
  return {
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
    ...overrides,
  }
}

function mountPane(
  action: import('@/features/rulesets/contracts/playContract').RulesetCombatAction,
  grid: GridCombat = stubGrid(),
  attrs: Record<string, unknown> = {},
) {
  return mount(EnemySpellcastingPane, {
    props: {
      action,
      currentActor: CASTER,
      tokens: [],
      grid,
    },
    attrs,
  })
}

function targetOptions(wrapper: ReturnType<typeof mount>) {
  return wrapper
    .findAll('[data-testid="spell-target-0"] option')
    .map(option => option.attributes('value'))
}

describe('EnemySpellcastingPane', () => {
  it('renders frequencies and emits a spellcasting intent for the selected target', async () => {
    const wrapper = mountPane(spellcastingAction([holdMonster()]))

    expect(wrapper.text()).toContain('Hold Monster')
    expect(wrapper.text()).toContain('(Lv.5)')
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

  it('renders at-will frequency and formats negative attack bonuses without +-', () => {
    const wrapper = mountPane(spellcastingAction([
      holdMonster({ spell_ref: 'spell:ray', spell_id: 'ray', name: 'Ray of Frost', usage: null, remaining: null, level: 0, slot_level: 0 }),
    ], { save_dc: undefined, attack_bonus: -1 }))

    expect(wrapper.text()).toContain('At Will')
    expect(wrapper.text()).toContain('Spell Attack -1')
    expect(wrapper.text()).not.toContain('+-1')
  })

  it('shows unavailable spells and their localized reasons below the selector', async () => {
    const wrapper = mountPane(spellcastingAction([
      holdMonster(),
      {
        spell_ref: 'spell:light', spell_id: 'light', name: 'Light', level: 0, slot_level: 0,
        available: false, blocked_reason: 'not_automated', usage: null, remaining: null,
      },
      {
        spell_ref: 'spell:shield', spell_id: 'shield', name: 'Shield', level: 1, slot_level: 1,
        available: false, blocked_reason: 'usage_spent', usage: { per_day: 1 }, remaining: 0,
      },
    ]))

    const options = wrapper.findAll('[data-testid="enemy-spellcasting-select"] option')
    expect(options.length).toBe(3)
    expect(options[1]!.attributes('disabled')).toBeDefined()
    expect(options[2]!.attributes('disabled')).toBeDefined()

    const rows = wrapper.findAll('[data-testid="enemy-spellcasting-unavailable-row"]')
    expect(rows.length).toBe(2)
    expect(rows[0]!.text()).toContain('Light')
    expect(rows[0]!.text()).toContain('not implemented')
    expect(rows[1]!.text()).toContain('Shield')
    expect(rows[1]!.text()).toContain("uses are spent")

    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({ spell_ref: 'spell:hold_monster' })
  })

  it('localizes usage_spent when every spell is blocked, and keeps unknown reasons raw', async () => {
    const wrapper = mountPane(spellcastingAction([
      {
        spell_ref: 'spell:shield', spell_id: 'shield', name: 'Shield', level: 1, slot_level: 1,
        available: false, blocked_reason: 'usage_spent', usage: { per_day: 1 }, remaining: 0,
      },
      {
        spell_ref: 'spell:odd', spell_id: 'odd', name: 'Odd', level: 1, slot_level: 1,
        available: false, blocked_reason: 'custom_blocker', usage: null, remaining: null,
      },
    ]))

    expect(wrapper.text()).toContain('0 left')
    expect(wrapper.find('[data-testid="enemy-spellcasting-blocked"]').text())
      .toContain("uses are spent")
    const rows = wrapper.findAll('[data-testid="enemy-spellcasting-unavailable-row"]')
    expect(rows[1]!.text()).toContain('custom_blocker')
    expect(wrapper.find('[data-testid="enemy-spellcasting-cast"]').attributes('disabled'))
      .toBeDefined()
    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')).toBeUndefined()
  })

  it('shows preview-unavailable instead of claiming no creatures are affected', () => {
    const wrapper = mountPane(
      spellcastingAction([fireball()]),
      stubGrid({ isGrid: true, canPlace: true, originPoint: { x: 2.5, y: 2.5 } }),
    )

    expect(wrapper.find('[data-testid="combat-spell-preview-unavailable"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="combat-spell-preview-none"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('No creatures affected')
  })

  it('omits target selection for self-scoped spells', async () => {
    const wrapper = mountPane(spellcastingAction([holdMonster({
      spell_ref: 'spell:invisibility', spell_id: 'invisibility', name: 'Invisibility',
      level: 2, slot_level: 2, mode: 'buff', target_scope: 'self',
    })]))

    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      type: 'spellcasting',
      spell_ref: 'spell:invisibility',
      target_ids: ['enemy:wyrmling-1'],
    })
  })

  it('sends area_origin for point area spells', async () => {
    const grid = stubGrid({ isGrid: true, canPlace: true, originPoint: { x: 2.5, y: 2.5 } })
    const wrapper = mountPane(spellcastingAction([fireball()]), grid)

    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toMatchObject({
      shape: 'sphere', size_ft: 20, area_aim: 'point',
    })

    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'spellcasting',
      actor_id: 'enemy:wyrmling-1',
      action_id: 'spellcasting',
      spell_ref: 'spell:fireball',
      area_origin: { x: 2.5, y: 2.5 },
    })
  })

  it('sends direction_deg for turned area spells', async () => {
    const grid = stubGrid({
      isGrid: true,
      canPlace: true,
      aimFrom: { x: 0, y: 0 },
      originPoint: { x: 0, y: 3 },
    })
    const wrapper = mountPane(spellcastingAction([fireball({
      spell_ref: 'spell:burning_hands', spell_id: 'burning_hands', name: 'Burning Hands',
      shape: 'cone', area_aim: 'angle', origin_mode: 'self', size_ft: 15, length_ft: 15, width_ft: 15,
    })]), grid)

    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toMatchObject({
      shape: 'cone', area_aim: 'angle',
    })

    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'spellcasting',
      actor_id: 'enemy:wyrmling-1',
      action_id: 'spellcasting',
      spell_ref: 'spell:burning_hands',
      direction_deg: 90,
    })
  })

  it('clears grid placement before announcing the newly selected spell', async () => {
    const log: string[] = []
    const grid = stubGrid({
      isGrid: true,
      canPlace: true,
      clearPlacement: () => { log.push('clear') },
    })
    const wrapper = mountPane(
      spellcastingAction([
        fireball(),
        fireball({
          spell_ref: 'spell:thunderwave', spell_id: 'thunderwave', name: 'Thunderwave',
          shape: 'cube', size_ft: 15,
        }),
      ]),
      grid,
      { onPlaceableChange: (value: unknown) => log.push(value ? 'placeable' : 'null') },
    )

    log.length = 0
    await wrapper.find('[data-testid="enemy-spellcasting-select"]').setValue('spell:thunderwave')

    expect(log).toEqual(['clear', 'placeable'])
    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toMatchObject({
      shape: 'cube', size_ft: 15,
    })
  })

  it('filters legal targets by target_side ally, enemy and any', async () => {
    const wrapper = mountPane(spellcastingAction([
      holdMonster({ spell_ref: 'spell:ally', spell_id: 'ally', name: 'Ally Spell', target_side: 'ally' }),
      holdMonster({ spell_ref: 'spell:enemy', spell_id: 'enemy', name: 'Enemy Spell', target_side: 'enemy' }),
      holdMonster({ spell_ref: 'spell:any', spell_id: 'any', name: 'Any Spell', target_side: 'any' }),
    ]))

    await wrapper.find('[data-testid="enemy-spellcasting-select"]').setValue('spell:ally')
    expect(targetOptions(wrapper)).toEqual(['', 'enemy:wyrmling-1', 'enemy:acolyte'])

    await wrapper.find('[data-testid="enemy-spellcasting-select"]').setValue('spell:enemy')
    expect(targetOptions(wrapper)).toEqual(['', 'player:gm', 'player:rogue'])

    await wrapper.find('[data-testid="enemy-spellcasting-select"]').setValue('spell:any')
    expect(targetOptions(wrapper)).toEqual(['', 'player:gm', 'player:rogue', 'enemy:wyrmling-1', 'enemy:acolyte'])
  })

  it('filters dead targets out of legal targets and default selection', async () => {
    const targets = [
      { actor_id: 'player:dead', name: 'Fallen', kind: 'player', side: 'party', hp: 0, max_hp: 12, is_dead: true },
      { actor_id: 'player:gm', name: 'Arden', kind: 'player', side: 'party', hp: 12, max_hp: 12 },
      { actor_id: 'player:rogue', name: 'Pip', kind: 'player', side: 'party', hp: 9, max_hp: 9 },
      { actor_id: 'enemy:acolyte', name: 'Acolyte', kind: 'enemy', side: 'enemy', hp: 20, max_hp: 20 },
    ]
    const action = spellcastingAction([holdMonster()], { targets })
    const wrapper = mountPane(action)

    expect(targetOptions(wrapper)).toEqual(['', 'player:gm', 'player:rogue'])
    expect((wrapper.find('[data-testid="spell-target-0"]').element as HTMLSelectElement).value)
      .toBe('player:gm')
    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({ target_ids: ['player:gm'] })

    // A target that dies on a later state refresh is dropped, not staged.
    await wrapper.setProps({
      action: spellcastingAction([holdMonster()], {
        targets: [
          { ...targets[0]! },
          { ...targets[1]!, is_dead: true },
          { ...targets[2]! },
          { ...targets[3]! },
        ],
      }),
    })
    expect(targetOptions(wrapper)).toEqual(['', 'player:rogue'])
    expect((wrapper.find('[data-testid="spell-target-0"]').element as HTMLSelectElement).value)
      .toBe('')
    expect(wrapper.find('[data-testid="enemy-spellcasting-cast"]').attributes('disabled'))
      .toBeDefined()
  })

  it('preserves target, count and resist choices across state refreshes and resets on spell change', async () => {
    const resist = holdMonster({
      spell_ref: 'spell:elemental', spell_id: 'elemental', name: 'Elemental Burst',
      resist_choice: ['fire', 'cold'],
    })
    const wrapper = mountPane(spellcastingAction([resist]))

    await wrapper.find('[data-testid="spell-target-0"]').setValue('player:rogue')
    await wrapper.find('[data-testid="enemy-spellcasting-resist"]').setValue('cold')

    // Same spell data with fresh object identities (state refresh).
    await wrapper.setProps({
      action: spellcastingAction([{ ...resist, remaining: 0 }]),
    })
    expect((wrapper.find('[data-testid="spell-target-0"]').element as HTMLSelectElement).value)
      .toBe('player:rogue')
    expect((wrapper.find('[data-testid="enemy-spellcasting-resist"]').element as HTMLSelectElement).value)
      .toBe('cold')

    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      target_ids: ['player:rogue'],
      resist_type: 'cold',
    })

    // Switching spells resets target and resist choice for the new spell.
    await wrapper.setProps({
      action: spellcastingAction([
        resist,
        holdMonster({
          spell_ref: 'spell:acid', spell_id: 'acid', name: 'Acid Splash',
          resist_choice: ['acid'],
        }),
      ]),
    })
    await wrapper.find('[data-testid="enemy-spellcasting-select"]').setValue('spell:acid')
    expect((wrapper.find('[data-testid="enemy-spellcasting-resist"]').element as HTMLSelectElement).value)
      .toBe('acid')
    expect((wrapper.find('[data-testid="spell-target-0"]').element as HTMLSelectElement).value)
      .toBe('player:gm')
  })

  it('validates multi-target counts and duplicate targets unless repeat_targets is set', async () => {
    const multi = holdMonster({ spell_ref: 'spell:multi', spell_id: 'multi', name: 'Multi', target_count: 2 })
    const wrapper = mountPane(spellcastingAction([multi]))
    const panel = wrapper.findComponent(SpellPlacementPanel)

    const countTwo = wrapper.findAll('button').find(btn => btn.text() === '2')
    expect(countTwo).toBeTruthy()
    await countTwo!.trigger('click')
    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      target_ids: ['player:gm', 'player:rogue'],
    })

    // Duplicate ids are invalid for a non-repeat spell.
    panel.vm.$emit('update:targets', ['player:gm', 'player:gm'])
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="enemy-spellcasting-cast"]').attributes('disabled'))
      .toBeDefined()

    // More than target_count entries is invalid.
    panel.vm.$emit('update:targets', ['player:gm', 'player:rogue', 'enemy:acolyte'])
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="enemy-spellcasting-cast"]').attributes('disabled'))
      .toBeDefined()

    // repeat_targets spells allow the same target in several slots.
    await wrapper.setProps({
      action: spellcastingAction([holdMonster({
        spell_ref: 'spell:beams', spell_id: 'beams', name: 'Beams', target_count: 2, repeat_targets: true,
      })]),
    })
    const repeatPanel = wrapper.findComponent(SpellPlacementPanel)
    repeatPanel.vm.$emit('update:targets', ['player:gm', 'player:gm'])
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="enemy-spellcasting-cast"]').attributes('disabled'))
      .toBeUndefined()
  })
})

describe('CombatActionDock spellcasting tab', () => {
  it('shows the enemy spellcasting tab only when a spellcasting action exists', () => {
    const without = mount(CombatActionDock, {
      props: {
        gameKey: 'g1', stateVersion: 1, actions: [], currentActor: TARGETS[3]!,
        economy: { action: true }, tokens: [], grid: stubGrid(),
        targetId: '', distanceToTarget: 0, tab: 'attack', spellRef: '', castOriginId: '',
      },
    })
    expect(without.find('[data-testid="enemy-spellcasting-pane"]').exists()).toBe(false)

    const withCast = mount(CombatActionDock, {
      props: {
        gameKey: 'g1', stateVersion: 1,
        actions: [spellcastingAction([holdMonster()])],
        currentActor: TARGETS[3]!,
        economy: { action: true }, tokens: [], grid: stubGrid(),
        targetId: '', distanceToTarget: 0, tab: 'enemy_spellcasting',
        spellRef: '', castOriginId: '',
      },
    })
    expect(withCast.find('[data-testid="enemy-spellcasting-pane"]').exists()).toBe(true)
  })

  it('clears preview highlights when entering or leaving the enemy spellcasting tab', async () => {
    const wrapper = mount(CombatActionDock, {
      props: {
        gameKey: 'g1', stateVersion: 1,
        actions: [
          spellcastingAction([holdMonster()]),
          { type: 'cast_spell', actor_id: 'player:gm', targets: TARGETS, spells: [] },
          { type: 'move', actor_id: 'player:gm', movement_remaining: 30 },
        ],
        currentActor: TARGETS[3]!,
        economy: { action: true }, tokens: [], grid: stubGrid(),
        targetId: '', distanceToTarget: 0, tab: 'spell',
        spellRef: '', castOriginId: '',
      },
    })

    await wrapper.setProps({ tab: 'enemy_spellcasting' })
    expect(wrapper.emitted('preview-affected')?.at(-1)?.[0]).toEqual([])

    await wrapper.setProps({ tab: 'spell' })
    expect(wrapper.emitted('preview-affected')?.at(-1)?.[0]).toEqual([])

    // Unmounting the player spell pane also emits an empty preview set.
    const beforeUnmount = wrapper.emitted('preview-affected')?.length || 0
    await wrapper.setProps({ tab: 'move' })
    expect(wrapper.emitted('preview-affected')?.at(-1)?.[0]).toEqual([])
    expect((wrapper.emitted('preview-affected')?.length || 0)).toBeGreaterThan(beforeUnmount)
  })

})
