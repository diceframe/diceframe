import { beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { i18n } from '@/lib/i18n'
import CombatSpellPane from '../../combat/CombatSpellPane.vue'
import CombatItemPanel from '../../combat/CombatItemPanel.vue'
import FieldSpellForm from '../../field/FieldSpellForm.vue'
import FieldAdjudications from '../../field/FieldAdjudications.vue'
import WishBranchControls from '../WishBranchControls.vue'
import type { GridCombat } from '../../combat/useGridCombat'
import type {
  RulesetAdjudication,
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatSpell,
} from '@/features/rulesets/contracts/playContract'
import {
  MAX_WISH_TEXT,
  buildFieldWishCastPayload,
  initialWishBranchState,
  wishBranchStateValid,
  type WishBranchOption,
} from '@/features/rulesets/dnd2024/wish/wishContract'
import en from '@/i18n/locales/en.json'
import zhCN from '@/i18n/locales/zh-CN.json'
import ja from '@/i18n/locales/ja.json'
import de from '@/i18n/locales/de.json'
import ru from '@/i18n/locales/ru.json'

const BRANCHES: WishBranchOption[] = [
  { id: 'duplicate_spell', route: 'duplicate_spell', max_spell_level: 8 },
  { id: 'object_creation', route: 'gm_text', player_text: 'optional' },
  { id: 'instant_health', route: 'gm_text', player_text: 'optional' },
  { id: 'resistance', route: 'gm_text', player_text: 'optional' },
  { id: 'spell_immunity', route: 'gm_text', player_text: 'optional' },
  { id: 'sudden_learning', route: 'gm_text', player_text: 'optional' },
  { id: 'roll_redo', route: 'gm_text', player_text: 'optional' },
  { id: 'reshape_reality', route: 'gm_text', player_text: 'required' },
]

const ACTORS: RulesetCombatActor[] = [
  { actor_id: 'player:u1', name: 'Hero', kind: 'player', side: 'party', hp: 30, max_hp: 30 },
  { actor_id: 'player:u2', name: 'Ally', kind: 'player', side: 'party', hp: 10, max_hp: 30 },
  { actor_id: 'enemy:e1', name: 'Goblin', kind: 'enemy', side: 'enemy', hp: 7, max_hp: 7 },
]

const CHROMATIC: RulesetCombatSpell = {
  spell_ref: 'spell:chromatic_orb',
  name: 'Chromatic Orb',
  level: 1,
  casting_time: 'Action',
  available_slot_levels: [0],
  mode: 'attack',
  target_scope: 'creature',
  target_side: 'enemy',
  target_count: 1,
  damage_type_choice: ['acid', 'cold', 'fire'],
}

const CURE_WOUNDS: RulesetCombatSpell = {
  spell_ref: 'spell:cure_wounds',
  name: 'Cure Wounds',
  level: 1,
  casting_time: 'Action',
  available_slot_levels: [0],
  mode: 'heal',
  target_scope: 'creature',
  target_side: 'ally',
  target_count: 1,
}

const WISH_SPELL: RulesetCombatSpell = {
  spell_ref: 'spell:wish',
  name: 'Wish',
  level: 9,
  casting_time: 'Action',
  available_slot_levels: [9],
  adjudication: true,
  required_targets: false,
  branches: BRANCHES,
  replicate_options: [CHROMATIC, CURE_WOUNDS],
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
    placingOrigin: false,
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

function mountCombatWish() {
  const action: RulesetCombatAction = {
    type: 'cast_spell',
    actor_id: 'player:u1',
    expected_version: 3,
    spells: [WISH_SPELL],
    targets: ACTORS,
  }
  return mount(CombatSpellPane, {
    global: { plugins: [i18n] },
    props: {
      gameKey: 'g1',
      stateVersion: 3,
      spellAction: action,
      currentActor: ACTORS[0],
      tokens: [],
      grid: stubGrid(),
      busy: false,
      spellRef: 'spell:wish',
      castOriginId: '',
    },
  })
}

function castButton(wrapper: ReturnType<typeof mountCombatWish>) {
  return wrapper.findAll('button').find(button => button.text().includes('施放法术'))!
}

describe('wish V3 contracts and UI', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('ships every wish label in all five locales', () => {
    const keys = [
      'wishBranchLabel', 'wishBranchDuplicateSpell', 'wishBranchObjectCreation',
      'wishBranchInstantHealth', 'wishBranchResistance', 'wishBranchSpellImmunity',
      'wishBranchSuddenLearning', 'wishBranchRollRedo', 'wishBranchReshapeReality',
      'wishReplicateSpellLabel', 'wishReplicateTargetLabel', 'wishReplicateDamageTypeLabel',
      'wishTextLabel', 'wishTextPlaceholder', 'wishTextRequired',
      'fieldAdjudicationBranch', 'fieldAdjudicationWish',
    ]
    for (const locale of [en, zhCN, ja, de, ru]) {
      for (const key of keys) expect(key in locale, key).toBe(true)
    }
  })

  it('WishBranchControls renders all 8 branches and requires reshape text', async () => {
    const state = initialWishBranchState()
    const wrapper = mount(WishBranchControls, {
      global: { plugins: [i18n] },
      props: {
        branches: BRANCHES,
        replicateOptions: [CHROMATIC, CURE_WOUNDS],
        targets: ACTORS,
        actorId: 'player:u1',
        context: 'field',
        modelValue: state,
      },
    })
    const select = wrapper.find('[data-testid="wish-branch-select"]')
    expect(select.findAll('option')).toHaveLength(8)

    await select.setValue('reshape_reality')
    expect(wrapper.find('[data-testid="wish-text-required"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="wish-replicate-spell-select"]').exists()).toBe(false)
    await wrapper.find('[data-testid="wish-text-input"]').setValue('Restore the bridge')
    expect(wrapper.find('[data-testid="wish-text-required"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('builds field wish payloads for duplicate and gm_text with validity checks', () => {
    const state = { ...initialWishBranchState(), branch: 'duplicate_spell', replicateRef: 'spell:cure_wounds' }
    expect(wishBranchStateValid(state, BRANCHES, [CURE_WOUNDS], 'field')).toBe(false)
    state.targetId = 'player:u2'
    expect(wishBranchStateValid(state, BRANCHES, [CURE_WOUNDS], 'field')).toBe(true)
    expect(buildFieldWishCastPayload(WISH_SPELL, 'player:u1', state)).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:wish',
      slot_level: 9,
      branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:cure_wounds', target_id: 'player:u2' },
    })

    const textState = { ...initialWishBranchState(), branch: 'reshape_reality', wishText: '  a wish  ' }
    expect(wishBranchStateValid({ ...textState, wishText: '' }, BRANCHES, [], 'field')).toBe(false)
    expect(wishBranchStateValid({ ...textState, wishText: 'x'.repeat(MAX_WISH_TEXT + 1) }, BRANCHES, [], 'field')).toBe(false)
    expect(buildFieldWishCastPayload(WISH_SPELL, 'player:u1', textState)).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:wish',
      slot_level: 9,
      branch: 'reshape_reality',
      wish_text: 'a wish',
    })
  })

  it('CombatSpellPane stages duplicate branch with inner spell_ref, target and damage_type', async () => {
    const wrapper = mountCombatWish()
    await flushPromises()
    await wrapper.find('[data-testid="wish-damage-type-select"]').setValue('cold')
    const cast = castButton(wrapper)
    expect(cast.attributes('disabled')).toBeUndefined()
    await cast.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:wish',
      slot_level: 9,
      branch: 'duplicate_spell',
      replicate: {
        spell_ref: 'spell:chromatic_orb',
        target_id: 'enemy:e1',
        damage_type: 'cold',
      },
    })
    wrapper.unmount()
  })

  it('CombatSpellPane blocks empty reshape statement and stages wish_text without replicate', async () => {
    const wrapper = mountCombatWish()
    await wrapper.vm.$nextTick()
    await wrapper.find('[data-testid="wish-branch-select"]').setValue('reshape_reality')
    const cast = castButton(wrapper)
    expect(cast.attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="wish-text-input"]').setValue('I wish for peace')
    expect(cast.attributes('disabled')).toBeUndefined()
    await cast.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:wish',
      slot_level: 9,
      branch: 'reshape_reality',
      wish_text: 'I wish for peace',
    })
    wrapper.unmount()
  })

  it('CombatItemPanel stages ring activate_item with branch and replicate / wish_text', async () => {
    const action: RulesetCombatAction = {
      type: 'activate_item',
      actor_id: 'player:u1',
      items: [{
        item_ref: 'item:ring',
        item_target: 'inst:ring',
        name: 'Ring of Three Wishes',
        charges: 3,
        spells: [{
          spell: 'wish',
          charge_cost: 1,
          branches: BRANCHES,
          replicate_options: [CURE_WOUNDS],
        }],
      }],
      targets: ACTORS,
    }
    const wrapper = mount(CombatItemPanel, {
      global: { plugins: [i18n] },
      props: { action },
    })
    await flushPromises()
    await wrapper.find('[data-testid="wish-replicate-target-select"]').setValue('player:u2')
    const button = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('combatActivateItemBtn')))!
    expect(button.attributes('disabled')).toBeUndefined()
    await button.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'activate_item',
      actor_id: 'player:u1',
      item_ref: 'inst:ring',
      spell: 'wish',
      branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:cure_wounds', target_id: 'player:u2' },
    })

    await wrapper.find('[data-testid="wish-branch-select"]').setValue('reshape_reality')
    expect(button.attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="wish-text-input"]').setValue('three wishes')
    await button.trigger('click')
    const last = wrapper.emitted('stage')?.at(-1)?.[0] as Record<string, unknown>
    expect(last.branch).toBe('reshape_reality')
    expect(last.wish_text).toBe('three wishes')
    expect(last.replicate).toBeUndefined()
    wrapper.unmount()
  })

  it('FieldAdjudications shows branch label and wish text on GM and player cards', () => {
    const base: RulesetAdjudication = {
      adjudication_id: 'sa_w1',
      status: 'pending',
      actor_id: 'player:u1',
      spell_ref: 'spell:wish',
      spell_name: 'Wish',
      level: 9,
      slot_level: 9,
      branch: 'reshape_reality',
      request_text: 'Rebuild the tower',
    }
    const gm = mount(FieldAdjudications, {
      global: { plugins: [i18n] },
      props: {
        isGm: true,
        adjudications: [base, { ...base, adjudication_id: 'sa_w2', status: 'resolved', text: 'done' }],
      },
    })
    expect(gm.find('[data-testid="adjudication-gm-card"] [data-testid="adjudication-branch"]').text()).toContain('重塑现实')
    expect(gm.find('[data-testid="adjudication-gm-card"] [data-testid="adjudication-wish-text"]').text()).toContain('Rebuild the tower')
    expect(gm.find('[data-testid="adjudication-gm-resolved"] [data-testid="adjudication-wish-text"]').text()).toContain('Rebuild the tower')
    gm.unmount()

    const player = mount(FieldAdjudications, {
      global: { plugins: [i18n] },
      props: { isGm: false, adjudications: [base] },
    })
    expect(player.find('[data-testid="adjudication-player-card"] [data-testid="adjudication-branch"]').text()).toContain('重塑现实')
    expect(player.find('[data-testid="adjudication-player-card"] [data-testid="adjudication-wish-text"]').text()).toContain('Rebuild the tower')
    player.unmount()
  })

  it('FieldSpellForm emits field wish duplicate payload after extraction', async () => {
    const action: RulesetCombatAction = {
      type: 'cast_spell',
      actor_id: 'player:u1',
      spells: [WISH_SPELL],
      targets: ACTORS,
    }
    const wrapper = mount(FieldSpellForm, {
      global: { plugins: [i18n] },
      props: {
        spellAction: action,
        selectedSpell: WISH_SPELL,
        targets: ACTORS,
        busy: false,
        spellRef: 'spell:wish',
        targetId: '',
      },
    })
    await flushPromises()
    await wrapper.find('[data-testid="wish-replicate-spell-select"]').setValue('spell:cure_wounds')
    await wrapper.find('[data-testid="wish-replicate-target-select"]').setValue('player:u2')
    const button = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('rulesetExecuteAction')))!
    expect(button.attributes('disabled')).toBeUndefined()
    await button.trigger('click')
    expect(wrapper.emitted('submit')?.at(-1)?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:wish',
      slot_level: 9,
      branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:cure_wounds', target_id: 'player:u2' },
    })
    wrapper.unmount()
  })

  it('WishBranchControls refreshes damageType, resistType and targetId when switching replicateRef', async () => {
    const SELF_BUFF: RulesetCombatSpell = {
      spell_ref: 'spell:blur',
      name: 'Blur',
      level: 2,
      casting_time: 'Action',
      available_slot_levels: [0],
      mode: 'buff',
      target_scope: 'self',
    }
    const PROT_ENERGY: RulesetCombatSpell = {
      spell_ref: 'spell:protection_from_energy',
      name: 'Protection from Energy',
      level: 3,
      casting_time: 'Action',
      available_slot_levels: [0],
      mode: 'buff',
      target_scope: 'self',
      resist_choice: ['acid', 'cold', 'fire'],
    }
    const action: RulesetCombatAction = {
      type: 'activate_item',
      actor_id: 'player:u1',
      items: [{
        item_ref: 'item:ring',
        item_target: 'inst:ring',
        name: 'Ring of Three Wishes',
        charges: 3,
        spells: [{
          spell: 'wish',
          charge_cost: 1,
          branches: BRANCHES,
          replicate_options: [CURE_WOUNDS, CHROMATIC, SELF_BUFF, PROT_ENERGY],
        }],
      }],
      targets: ACTORS,
    }
    const wrapper = mount(CombatItemPanel, {
      global: { plugins: [i18n] },
      props: { action },
    })
    await flushPromises()
    await wrapper.find('[data-testid="wish-replicate-target-select"]').setValue('player:u2')

    // Switch from Cure Wounds (no damage choice, ally target) to Chromatic Orb (damage choice, enemy target).
    await wrapper.find('[data-testid="wish-replicate-spell-select"]').setValue('spell:chromatic_orb')
    await flushPromises()
    expect((wrapper.find('[data-testid="wish-damage-type-select"]').element as HTMLSelectElement).value).toBe('acid')
    expect((wrapper.find('[data-testid="wish-replicate-target-select"]').element as HTMLSelectElement).value).toBe('')
    await wrapper.find('[data-testid="wish-replicate-target-select"]').setValue('enemy:e1')
    const button = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('combatActivateItemBtn')))!
    await button.trigger('click')
    expect(wrapper.emitted('stage')?.at(-1)?.[0]).toEqual({
      type: 'activate_item',
      actor_id: 'player:u1',
      item_ref: 'inst:ring',
      spell: 'wish',
      branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:chromatic_orb', target_id: 'enemy:e1', damage_type: 'acid' },
    })

    // Switch to a self-target spell with resist_choice: target resets to self, damageType clears, resistType initializes.
    await wrapper.find('[data-testid="wish-replicate-spell-select"]').setValue('spell:protection_from_energy')
    await flushPromises()
    await button.trigger('click')
    expect(wrapper.emitted('stage')?.at(-1)?.[0]).toEqual({
      type: 'activate_item',
      actor_id: 'player:u1',
      item_ref: 'inst:ring',
      spell: 'wish',
      branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:protection_from_energy', target_id: 'player:u1', resist_type: 'acid' },
    })
    wrapper.unmount()
  })

})
