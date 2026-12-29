import { beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { i18n } from '@/lib/i18n'
import CombatSpellPane from '../../combat/CombatSpellPane.vue'
import CombatItemPanel from '../../combat/CombatItemPanel.vue'
import WishBranchControls from '../WishBranchControls.vue'
import type { GridCombat } from '../../combat/useGridCombat'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatSpell,
} from '@/features/rulesets/contracts/playContract'
import {
  initialWishBranchState,
  type WishBranchOption,
} from '@/features/rulesets/dnd2024/wish/wishContract'

const BRANCHES: WishBranchOption[] = [
  { id: 'duplicate_spell', route: 'duplicate_spell', max_spell_level: 8 },
  { id: 'object_creation', route: 'gm_text', player_text: 'optional' },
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

describe('wish V3 post-review regressions', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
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

  it('WishBranchControls filters dead targets for revive vs living and clears stale declarationLabel', async () => {
    const DEAD_ALLY: RulesetCombatActor = {
      actor_id: 'player:u3', name: 'Fallen', kind: 'player', side: 'party', hp: 0, max_hp: 20, is_dead: true,
    }
    const REVIVIFY: RulesetCombatSpell = {
      spell_ref: 'spell:revivify', name: 'Revivify', level: 3, casting_time: 'Action',
      available_slot_levels: [0], mode: 'revive', target_scope: 'creature', target_side: 'ally', target_count: 1,
    }
    const IDENTIFY: RulesetCombatSpell = {
      spell_ref: 'spell:identify', name: 'Identify', level: 1, casting_time: '1 minute',
      available_slot_levels: [0], mode: 'adjudication', target_kind: 'object', required_targets: true,
    }
    const LEGEND_LORE: RulesetCombatSpell = {
      spell_ref: 'spell:legend_lore', name: 'Legend Lore', level: 5, casting_time: '10 minutes',
      available_slot_levels: [0], mode: 'adjudication', target_kind: 'object', required_targets: true,
    }
    const state = reactive(initialWishBranchState())
    const wrapper = mount(WishBranchControls, {
      global: { plugins: [i18n] },
      props: {
        branches: BRANCHES,
        replicateOptions: [CURE_WOUNDS, REVIVIFY, IDENTIFY, LEGEND_LORE],
        targets: [...ACTORS, DEAD_ALLY],
        actorId: 'player:u1',
        context: 'field',
        modelValue: state,
        'onUpdate:modelValue': (v: typeof state) => Object.assign(state, v),
      },
    })
    await flushPromises()
    const healOpts = wrapper.find('[data-testid="wish-replicate-target-select"]').findAll('option').map(o => o.element.value)
    expect(healOpts).toContain('player:u2')
    expect(healOpts).not.toContain('player:u3')

    await wrapper.find('[data-testid="wish-replicate-spell-select"]').setValue('spell:revivify')
    await flushPromises()
    const revOpts = wrapper.find('[data-testid="wish-replicate-target-select"]').findAll('option').map(o => o.element.value)
    expect(revOpts).toEqual(['', 'player:u3'])

    await wrapper.find('[data-testid="wish-replicate-spell-select"]').setValue('spell:identify')
    await flushPromises()
    await wrapper.find('[data-testid="wish-replicate-declaration"]').setValue('ancient sword')
    expect(state.declarationLabel).toBe('ancient sword')
    await wrapper.find('[data-testid="wish-replicate-spell-select"]').setValue('spell:legend_lore')
    await flushPromises()
    expect(state.declarationLabel).toBe('')
    wrapper.unmount()
  })

  it('CombatSpellPane clamps duplicated upcastable spell target limit to its base level', async () => {
    const HOLD_PERSON: RulesetCombatSpell = {
      spell_ref: 'spell:hold_person',
      name: 'Hold Person',
      level: 2,
      casting_time: 'Action',
      available_slot_levels: [2, 9],
      mode: 'save_condition',
      target_scope: 'creature',
      target_side: 'enemy',
      target_count: 1,
      upcast_target_count: 1,
    }
    const action: RulesetCombatAction = {
      type: 'cast_spell',
      actor_id: 'player:u1',
      expected_version: 3,
      spells: [HOLD_PERSON, { ...WISH_SPELL, replicate_options: [HOLD_PERSON] }],
      targets: [...ACTORS, { actor_id: 'enemy:e2', name: 'Orc', kind: 'enemy', side: 'enemy', hp: 15, max_hp: 15 }],
    }
    const wrapper = mount(CombatSpellPane, {
      global: { plugins: [i18n] },
      props: {
        gameKey: 'g1',
        stateVersion: 3,
        spellAction: action,
        currentActor: ACTORS[0],
        tokens: [],
        grid: stubGrid(),
        busy: false,
        spellRef: 'spell:hold_person',
        castOriginId: '',
      },
    })
    await flushPromises()
    const slotSelect = wrapper.findAll('select').find(s => s.findAll('option').some(o => o.element.value === '9'))
    expect(slotSelect).toBeDefined()
    await slotSelect!.setValue('9')
    await wrapper.setProps({ spellRef: 'spell:wish' })
    await flushPromises()
    const targetCountSelect = wrapper.findAll('select').find(s => s.findAll('option').some(o => o.element.value === '2' && o.text().includes('2')))
    expect(targetCountSelect).toBeUndefined()
    wrapper.unmount()
  })
})
