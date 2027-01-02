import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import CombatActionDock from '../CombatActionDock.vue'
import CombatAttackPane from '../CombatAttackPane.vue'
import SummonControls from '../SummonControls.vue'
import type { TeleportCast } from '../useTeleportCast'
import type { GridCombat } from '../useGridCombat'
import type { RulesetCombatAction, RulesetCombatActor, RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'

function stubPlacement(): TeleportCast {
  return {
    distance: 10,
    setDistance: vi.fn(),
    usableCell: null,
    clearCell: vi.fn(),
  } as unknown as TeleportCast
}

function stubGrid(): GridCombat {
  return {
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
  } as unknown as GridCombat
}

const FIND_FAMILIAR: RulesetCombatSpell = {
  spell_ref: 'spell:find_familiar',
  name: 'Find Familiar',
  level: 1,
  mode: 'summon',
  available_slot_levels: [0, 1],
  summon_kind: 'statblock',
  summon_forms: [
    { id: 'bat', name: 'Bat' },
    { id: 'imp', name: 'Imp', creature_type: 'fiend' },
  ],
  summon_creature_types: ['celestial', 'fey', 'fiend'],
  range: 30,
  range_base: 30,
}

const FAMILIAR_ROW: RulesetCombatAction = {
  type: 'familiar_attack',
  actor_id: 'player:gm',
  expected_version: 7,
  familiar: { actor_id: 'summon:find_familiar:gm', name: 'Imp', hp: 21, max_hp: 21 },
  attacks: [
    {
      id: 'sting-0',
      name: 'Sting',
      attack_bonus: 5,
      damage: [{ dice: '1d6+3', damage_type: 'piercing' }],
      range: 5,
      long_range: 5,
    },
  ],
  targets: [{ actor_id: 'enemy:goblin-1', name: 'Goblin', hp: 27, max_hp: 27, distance_ft: 5 }],
}

const FAR_TARGET: RulesetCombatActor = {
  actor_id: 'enemy:goblin-2', name: 'Far Goblin', hp: 27, max_hp: 27, distance_ft: 30,
}

describe('SummonControls creature type', () => {
  it('offers the creature type choice only when the chosen form carries none', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(SummonControls, {
      global: { plugins: [i18n] },
      props: {
        spell: FIND_FAMILIAR,
        grid: false,
        placement: stubPlacement(),
      },
    })

    expect(wrapper.find('[data-testid="summon-form-select"]').exists()).toBe(true)
    const typeSelect = wrapper.get('[data-testid="summon-creature-type-select"]')
    expect(typeSelect.findAll('option').map(o => o.text())).toEqual([
      '选择生物类型…',
      '天界生物',
      '妖精',
      '邪魔',
    ])

    await wrapper.get('[data-testid="summon-form-select"]').setValue('bat')
    expect(wrapper.find('[data-testid="summon-creature-type-select"]').exists()).toBe(true)

    // A special form carries its own creature type, so the choice is hidden.
    await wrapper.get('[data-testid="summon-form-select"]').setValue('imp')
    expect(wrapper.find('[data-testid="summon-creature-type-select"]').exists()).toBe(false)
    wrapper.unmount()
  })
})

describe('CombatAttackPane familiar attack', () => {
  it('renders and stages a familiar_attack forgo payload', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CombatAttackPane, {
      global: { plugins: [i18n] },
      props: {
        attackAction: null,
        familiarAction: FAMILIAR_ROW,
        lightActions: [],
        cleaveAction: null,
        targetId: 'enemy:goblin-1',
        targets: FAMILIAR_ROW.targets || [],
        distanceToTarget: 5,
      },
    })

    expect(wrapper.find('[data-testid="familiar-attack-panel"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="familiar-attack-summary"]').text()).toContain('Imp')
    const options = wrapper.get('[data-testid="familiar-attack-select"]').findAll('option')
    expect(options.map(o => o.attributes('value'))).toEqual(['sting-0'])
    expect(options[0]!.text()).toContain('穿刺')
    expect(options[0]!.text()).not.toContain('piercing')

    const btn = wrapper.get('[data-testid="familiar-attack-btn"]')
    expect(btn.attributes('disabled')).toBeUndefined()
    await btn.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'familiar_attack',
      actor_id: 'player:gm',
      target_id: 'enemy:goblin-1',
      attack_id: 'sting-0',
    })
    wrapper.unmount()
  })

  it('filters familiar targets by attack range and disables an out-of-range target', () => {
    i18n.global.locale.value = 'zh-CN'
    const row = {
      ...FAMILIAR_ROW,
      targets: [...(FAMILIAR_ROW.targets || []), FAR_TARGET],
    }
    const wrapper = mount(CombatAttackPane, {
      global: { plugins: [i18n] },
      props: {
        attackAction: null,
        familiarAction: row,
        lightActions: [],
        cleaveAction: null,
        targetId: 'enemy:goblin-1',
        targets: row.targets || [],
        distanceToTarget: 5,
      },
    })
    expect(
      wrapper.get('[data-testid="familiar-attack-target"]')
        .findAll('option')
        .map(o => o.attributes('value')),
    ).toEqual(['', 'enemy:goblin-1'])
    expect(wrapper.get('[data-testid="familiar-attack-btn"]').attributes('disabled')).toBeUndefined()

    const far = mount(CombatAttackPane, {
      global: { plugins: [i18n] },
      props: {
        attackAction: null,
        familiarAction: row,
        lightActions: [],
        cleaveAction: null,
        targetId: 'enemy:goblin-2',
        targets: row.targets || [],
        distanceToTarget: 30,
      },
    })
    expect(far.get('[data-testid="familiar-attack-btn"]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
    far.unmount()
  })
})

describe('CombatActionDock familiar attack', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })
  afterEach(() => {
    window.localStorage.clear()
  })

  it('uses familiar targets instead of attack targets when both exist', async () => {
    i18n.global.locale.value = 'zh-CN'
    const attackRow: RulesetCombatAction = {
      type: 'attack',
      actor_id: 'player:gm',
      weapons: [],
      targets: [FAR_TARGET],
    }
    const familiarRow = { ...FAMILIAR_ROW, targets: [FAMILIAR_ROW.targets![0]] }
    const wrapper = mount(CombatActionDock, {
      global: { plugins: [i18n] },
      props: {
        gameKey: 'g1',
        stateVersion: 7,
        actions: [attackRow, familiarRow, { type: 'end_turn', actor_id: 'player:gm' }],
        currentActor: { actor_id: 'player:gm', name: 'Warlock', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: 'enemy:goblin-1',
        distanceToTarget: 5,
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
      },
    })
    await wrapper.get('[data-df-segmented-option="classic"]').trigger('click')
    expect(
      wrapper.get('[data-testid="familiar-attack-target"]')
        .findAll('option')
        .map(o => o.attributes('value')),
    ).toEqual(['', 'enemy:goblin-1'])
    expect(
      wrapper.find('[data-testid="familiar-attack-target"] option[value="enemy:goblin-2"]').exists(),
    ).toBe(false)
    wrapper.unmount()
  })

  it('shows the attack tab when only familiar_attack is available and stages it', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(CombatActionDock, {
      global: { plugins: [i18n] },
      props: {
        gameKey: 'g1',
        stateVersion: 7,
        actions: [FAMILIAR_ROW, { type: 'end_turn', actor_id: 'player:gm' }],
        currentActor: { actor_id: 'player:gm', name: 'Warlock', kind: 'player', hp: 18, max_hp: 20 },
        economy: { action: true, bonus_action: true, movement: 30 },
        tokens: [],
        grid: stubGrid(),
        targetId: 'enemy:goblin-1',
        distanceToTarget: 5,
        tab: 'attack',
        spellRef: '',
        castOriginId: '',
      },
    })

    await wrapper.get('[data-df-segmented-option="classic"]').trigger('click')
    expect(wrapper.find('[data-testid="combat-dock-waiting"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some(b => b.text().includes('武器') || b.text().includes('Weapon'))).toBe(true)
    await wrapper.get('[data-testid="familiar-attack-btn"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'familiar_attack',
      actor_id: 'player:gm',
      target_id: 'enemy:goblin-1',
      attack_id: 'sting-0',
    })
    wrapper.unmount()
  })
})
