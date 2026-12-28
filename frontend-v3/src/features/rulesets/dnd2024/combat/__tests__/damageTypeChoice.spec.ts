import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { i18n } from '@/lib/i18n'
import CombatActionDock from '../CombatActionDock.vue'
import CombatSpecialActionsPane from '../CombatSpecialActionsPane.vue'
import EnemySpellcastingPane from '../EnemySpellcastingPane.vue'
import LegendaryActionForm from '../LegendaryActionForm.vue'
import { buildCastPayload } from '../spellPayload'
import type { GridCombat } from '../useGridCombat'
import type {
  RulesetCombatAction,
  RulesetCombatSpell,
  RulesetLegendaryActionRow,
} from '@/features/rulesets/contracts/playContract'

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

const CHROMATIC_ORB: RulesetCombatSpell = {
  spell_ref: 'spell:chromatic_orb',
  name: 'Chromatic Orb',
  level: 1,
  mode: 'spell_attack',
  target_side: 'enemy',
  target_count: 1,
  available_slot_levels: [1],
  damage_type_choice: ['acid', 'cold', 'fire', 'lightning', 'poison', 'thunder'],
}

const FIRE_BOLT: RulesetCombatSpell = {
  spell_ref: 'spell:fire_bolt',
  name: 'Fire Bolt',
  level: 0,
  mode: 'spell_attack',
  target_side: 'enemy',
  target_count: 1,
  available_slot_levels: [0],
}

const CAST_ACTION: RulesetCombatAction = {
  type: 'cast_spell',
  actor_id: 'player:u1',
  expected_version: 1,
  spells: [CHROMATIC_ORB],
  targets: [
    { actor_id: 'player:u1', name: 'Hero', kind: 'player', side: 'party', hp: 20, max_hp: 20 },
    { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', hp: 7, max_hp: 7 },
  ],
}

function mountSpellDock(spell: RulesetCombatSpell) {
  i18n.global.locale.value = 'zh-CN'
  return mount(CombatActionDock, {
    global: { plugins: [i18n] },
    props: {
      gameKey: 'g1',
      stateVersion: 1,
      actions: [{ ...CAST_ACTION, spells: [spell] }],
      currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 20, max_hp: 20 },
      economy: { action: true, bonus_action: true, movement: 30 },
      tokens: [],
      grid: stubGrid(),
      sceneObjects: [],
      targetId: '',
      distanceToTarget: 0,
      tab: 'spell',
      spellRef: '',
      castOriginId: '',
    },
  })
}

describe('cast-time damage type choice', () => {
  it('requires a valid damage type for spells that declare damage_type_choice', () => {
    const base = {
      actorId: 'player:wiz',
      spell: {
        spell_ref: 'spell:chromatic_orb',
        mode: 'spell_attack',
        damage_type_choice: ['acid', 'cold', 'fire'],
      },
      slotLevel: 1,
      targets: ['enemy:g1'],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      spendLuck: false,
      overchannel: false,
    }
    expect(buildCastPayload(base)).toBeNull()
    expect(buildCastPayload({ ...base, damageType: 'force' })).toBeNull()
    expect(buildCastPayload({ ...base, damageType: 'cold' })).toEqual({
      type: 'cast_spell',
      actor_id: 'player:wiz',
      spell_ref: 'spell:chromatic_orb',
      slot_level: 1,
      target_id: 'enemy:g1',
      damage_type: 'cold',
    })
    const plain = buildCastPayload({
      ...base,
      spell: { spell_ref: 'spell:fire_bolt', mode: 'spell_attack' },
      damageType: 'cold',
    })
    expect(plain).toEqual({
      type: 'cast_spell',
      actor_id: 'player:wiz',
      spell_ref: 'spell:fire_bolt',
      slot_level: 1,
      target_id: 'enemy:g1',
    })
  })

  it('renders the choice picker and sends the selected damage_type in the cast payload', async () => {
    const wrapper = mountSpellDock(CHROMATIC_ORB)
    const picker = wrapper.find('[data-testid="combat-spell-damage-type"]')
    expect(picker.exists()).toBe(true)
    expect(picker.findAll('option').map(option => option.attributes('value'))).toEqual([
      'acid', 'cold', 'fire', 'lightning', 'poison', 'thunder',
    ])

    await wrapper.find('[data-testid="spell-target-0"]').setValue('enemy:goblin-1')
    await picker.setValue('fire')
    const cast = wrapper.findAll('button').find(button => button.text().includes('施放法术'))
    expect(cast).toBeTruthy()
    await cast!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      type: 'cast_spell',
      spell_ref: 'spell:chromatic_orb',
      target_id: 'enemy:goblin-1',
      damage_type: 'fire',
    })
    wrapper.unmount()
  })

  it('sends the chosen damage type from the enemy spellcasting pane', async () => {
    const action = {
      type: 'spellcasting',
      label: 'Spellcasting',
      actor_id: 'enemy:wyrmling-1',
      action_id: 'spellcasting',
      cost: 'action',
      attack_bonus: 5,
      targets: CAST_ACTION.targets,
      spells: [{
        spell_ref: 'spell:chromatic_orb',
        spell_id: 'chromatic_orb',
        name: 'Chromatic Orb',
        level: 1,
        slot_level: 1,
        available: true,
        blocked_reason: '',
        usage: null,
        remaining: null,
        mode: 'spell_attack',
        target_side: 'enemy',
        target_count: 1,
        damage_type_choice: ['acid', 'cold', 'fire', 'lightning', 'poison', 'thunder'],
      }],
    } as unknown as RulesetCombatAction
    const caster = {
      actor_id: 'enemy:wyrmling-1', name: 'Wyrmling', kind: 'enemy', side: 'enemy',
      hp: 60, max_hp: 60,
    }
    const wrapper = mount(EnemySpellcastingPane, {
      props: { action, currentActor: caster, tokens: [], grid: stubGrid() },
    })
    const picker = wrapper.find('[data-testid="enemy-spellcasting-damage-type"]')
    expect(picker.exists()).toBe(true)
    await picker.setValue('cold')
    await wrapper.find('[data-testid="enemy-spellcasting-cast"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      spell_ref: 'spell:chromatic_orb',
      damage_type: 'cold',
    })
    wrapper.unmount()
  })

  it('omits the picker and damage_type for spells without a choice', async () => {
    const wrapper = mountSpellDock(FIRE_BOLT)
    expect(wrapper.find('[data-testid="combat-spell-damage-type"]').exists()).toBe(false)
    const cast = wrapper.findAll('button').find(button => button.text().includes('施放法术'))
    expect(cast).toBeTruthy()
    await cast!.trigger('click')
    const payload = wrapper.emitted('stage')?.[0]?.[0] as Record<string, unknown>
    expect(payload.damage_type).toBeUndefined()
    wrapper.unmount()
  })

  it('sends damage_type from the legendary spellcasting form', async () => {
    i18n.global.locale.value = 'zh-CN'
    const option = {
      type: 'legendary_action',
      window_id: 'win-1',
      actor_id: 'enemy:dragon-1',
      actor_name: 'Dragon',
      option_id: 'orb',
      label: 'Chromatic Orb',
      cost: 1,
      available: true,
      blocked_reason: '',
      uses_left: 2,
      effect_kind: 'spellcasting',
      targets: CAST_ACTION.targets,
      spell: 'chromatic_orb',
      spell_ref: 'spell:chromatic_orb',
      spell_id: 'chromatic_orb',
      name: 'Chromatic Orb',
      level: 1,
      slot_level: 1,
      mode: 'spell_attack',
      target_side: 'enemy',
      target_count: 1,
      repeat_targets: false,
      damage_type_choice: ['acid', 'cold', 'fire', 'lightning', 'poison', 'thunder'],
    } as unknown as RulesetLegendaryActionRow
    const wrapper = mount(LegendaryActionForm, {
      global: { plugins: [i18n] },
      props: { option, tokens: [], grid: stubGrid() },
    })
    const picker = wrapper.find('[data-testid="legendary-damage-type"]')
    expect(picker.exists()).toBe(true)
    await wrapper.find('[data-testid="spell-target-0"]').setValue('player:u1')
    await wrapper.find('[data-testid="legendary-damage-type"]').setValue('cold')
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({
      type: 'legendary_action',
      option_id: 'orb',
      damage_type: 'cold',
    })
    wrapper.unmount()
  })
})

describe('damage type choices across combat projections', () => {
  it('preserves the chosen type after a fresh projection of the same spell', async () => {
    const wrapper = mountSpellDock(CHROMATIC_ORB)
    await wrapper.get('[data-testid="combat-spell-damage-type"]').setValue('fire')
    await wrapper.setProps({
      stateVersion: 2,
      actions: [{ ...CAST_ACTION, expected_version: 2, spells: [{ ...CHROMATIC_ORB }] }],
    })
    const cast = wrapper.findAll('button').find(button => button.text().includes('施放法术'))!
    await cast.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({ damage_type: 'fire' })
    await wrapper.setProps({
      stateVersion: 3,
      actions: [{ ...CAST_ACTION, expected_version: 3, spells: [{
        ...CHROMATIC_ORB, damage_type_choice: ['cold', 'lightning'],
      }] }],
    })
    await cast.trigger('click')
    expect(wrapper.emitted('stage')?.[1]?.[0]).toMatchObject({ damage_type: 'cold' })
    wrapper.unmount()
  })

  it('only sends a damage type for the selected multiattack branch', async () => {
    const wrapper = mount(CombatSpecialActionsPane, {
      props: {
        actions: [{
          type: 'multiattack',
          action_id: 'multiattack-0',
          actor_id: 'enemy:mage',
          targets: CAST_ACTION.targets,
          choice_ids: ['attacks_only', 'replace_with_cast'],
          choice_damage_type_choices: { replace_with_cast: ['acid', 'cold', 'fire'] },
        }],
        currentActor: null,
        targetId: 'player:u1',
      },
    })

    const branch = wrapper.get('#combat-multiattack-choice')
    expect(wrapper.find('[data-testid="multiattack-damage-type"]').exists()).toBe(false)
    await branch.setValue('replace_with_cast')
    await wrapper.get('[data-testid="multiattack-damage-type"]').setValue('cold')
    const stage = wrapper.get('[data-testid="combat-special-stage-btn"]')
    await stage.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      type: 'multiattack',
      choice: 'replace_with_cast',
      damage_type: 'cold',
    })

    await branch.setValue('attacks_only')
    await stage.trigger('click')
    expect(wrapper.emitted('stage')?.[1]?.[0]).toEqual({
      type: 'multiattack',
      actor_id: 'enemy:mage',
      action_id: 'multiattack-0',
      target_id: 'player:u1',
      choice: 'attacks_only',
    })
    wrapper.unmount()
  })

  it('sends the damage type for a fixed multiattack combo', async () => {
    const wrapper = mount(CombatSpecialActionsPane, {
      props: {
        actions: [{
          type: 'multiattack',
          action_id: 'multiattack-0',
          actor_id: 'enemy:mage',
          targets: CAST_ACTION.targets,
          damage_type_choice: ['acid', 'cold'],
        }],
        currentActor: null,
        targetId: 'player:u1',
      },
    })
    await wrapper.get('[data-testid="multiattack-damage-type"]').setValue('cold')
    await wrapper.get('[data-testid="combat-special-stage-btn"]').trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      type: 'multiattack',
      damage_type: 'cold',
    })
    wrapper.unmount()
  })
})
