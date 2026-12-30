import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { flushPromises } from '@vue/test-utils'
import { reactive } from 'vue'
import { i18n } from '@/lib/i18n'
import en from '@/i18n/locales/en.json'
import zhCN from '@/i18n/locales/zh-CN.json'
import ja from '@/i18n/locales/ja.json'
import de from '@/i18n/locales/de.json'
import ru from '@/i18n/locales/ru.json'
import RemoveConditionSelect from '../RemoveConditionSelect.vue'
import { removableConditionCodes, removeConditionSelectionValid } from '../removalCondition'
import CombatSpellPane from '../../combat/CombatSpellPane.vue'
import CombatItemPanel from '../../combat/CombatItemPanel.vue'
import FieldSpellForm from '../../field/FieldSpellForm.vue'
import { buildCastPayload } from '../../combat/spellPayload'
import { itemActivationPayload } from '../../combat/combatSupport'
import { fieldSpellPayload } from '../../field/fieldPanelHelpers'
import { buildSimpleReplicate, initialWishBranchState } from '../../wish/wishContract'
import type { GridCombat } from '../../combat/useGridCombat'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatSpell,
} from '@/features/rulesets/contracts/playContract'

const CHOICES = ['blinded', 'deafened', 'paralyzed', 'poisoned']
const GLOBAL_I18N = { plugins: [i18n] }

const ALLY_POISONED: RulesetCombatActor = {
  actor_id: 'player:u2', name: 'Poisoned Ally', side: 'party', kind: 'player',
  hp: 18, max_hp: 20, conditions: { poisoned: { source: 'test' }, blinded: { source: 'test' } },
}
const ALLY_HEALTHY: RulesetCombatActor = {
  actor_id: 'player:u3', name: 'Healthy Ally', side: 'party', kind: 'player',
  hp: 20, max_hp: 20, conditions: {},
}
const CASTER: RulesetCombatActor = {
  actor_id: 'player:u1', name: 'Caster', side: 'party', kind: 'player', hp: 25, max_hp: 25,
}

const LR_SPELL: RulesetCombatSpell = {
  spell_ref: 'spell:lesser_restoration', name: 'Lesser Restoration', level: 2,
  casting_time: 'Bonus Action', available_slot_levels: [2], mode: 'stabilize',
  target_side: 'ally', target_count: 1, remove_condition_choices: CHOICES,
}

function stubGrid(): GridCombat {
  return reactive({
    isGrid: false, board: null, cellSize: 5, diagonalRule: {}, selectedCell: null,
    reachable: new Set<string>(), canMove: false, placementArmed: false, canPlace: false,
    placingOrigin: false, originPoint: null, overlay: null, rangeCells: null, rangeGates: false,
    chooseCell: () => {}, chooseOrigin: () => {}, stageMove: () => {}, clearSelection: () => {},
  }) as unknown as GridCombat
}

describe('removalCondition helpers and payload builders', () => {
  it('lists only conditions the target currently holds, preserving declared order', () => {
    const targets = [CASTER, ALLY_POISONED, ALLY_HEALTHY]
    expect(removableConditionCodes(CHOICES, 'player:u2', targets)).toEqual(['blinded', 'poisoned'])
    expect(removableConditionCodes(CHOICES, 'player:u3', targets)).toEqual([])
    expect(removableConditionCodes(CHOICES, 'player:missing', targets)).toEqual([])
    expect(removableConditionCodes(undefined, 'player:u2', targets)).toEqual([])

    expect(removeConditionSelectionValid(CHOICES, 'poisoned', 'player:u2', targets)).toBe(true)
    expect(removeConditionSelectionValid(CHOICES, 'deafened', 'player:u2', targets)).toBe(false)
    expect(removeConditionSelectionValid(CHOICES, 'poisoned', 'player:u3', targets)).toBe(false)
    expect(removeConditionSelectionValid(undefined, '', 'player:u3', targets)).toBe(true)
  })

  it('emits remove_condition in cast, field and item payload builders', () => {
    const baseInput = {
      actorId: 'player:u1', spell: LR_SPELL, slotLevel: 2, targets: ['player:u2'],
      origin: null, degrees: null, resistType: '', teleportDistance: '', spendLuck: false, overchannel: false,
    }
    const cast = buildCastPayload({ ...baseInput, removeCondition: 'poisoned' })
    expect(cast).toMatchObject({ spell_ref: 'spell:lesser_restoration', target_id: 'player:u2', remove_condition: 'poisoned' })
    expect(buildCastPayload({ ...baseInput, removeCondition: 'unconscious' })).toBeNull()

    const field = fieldSpellPayload(LR_SPELL, 'player:u1', 2, false, '', 'player:u2', 'blinded')
    expect(field.remove_condition).toBe('blinded')

    const item = itemActivationPayload({
      type: 'activate_item', actorId: 'player:u1', itemRef: 'item:staff_of_healing',
      needsTarget: true, targetId: 'player:u2', spell: 'lesser_restoration',
      removeCondition: 'paralyzed',
    })
    expect(item).toMatchObject({ spell: 'lesser_restoration', target_id: 'player:u2', remove_condition: 'paralyzed' })
  })

  it('defines all 6 locale keys in all five locales', () => {
    const keys = [
      'removeConditionLabel', 'removeConditionNone',
      'removalCondBlinded', 'removalCondDeafened', 'removalCondParalyzed', 'removalCondPoisoned',
    ]
    for (const locale of [en, zhCN, ja, de, ru]) {
      const dict = locale as Record<string, unknown>
      for (const key of keys) expect(typeof dict[key] === 'string' && dict[key], `${key}`).toBeTruthy()
    }
  })
})

describe('RemoveConditionSelect', () => {
  it('emits model reset to first held choice and empty on target change', async () => {
    const wrapper = mount(RemoveConditionSelect, {
      props: {
        choices: CHOICES, targetId: 'player:u2', targets: [ALLY_POISONED, ALLY_HEALTHY],
        modelValue: '',
      },
      global: GLOBAL_I18N,
    })
    await flushPromises()
    const select = wrapper.find('[data-testid="remove-condition-select"]')
    expect(select.exists()).toBe(true)
    expect(select.findAll('option').map(o => o.attributes('value'))).toEqual(['blinded', 'poisoned'])
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['blinded'])

    await wrapper.setProps({ targetId: 'player:u3' })
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([''])
    expect(wrapper.find('[data-testid="remove-condition-empty"]').exists()).toBe(true)
  })
})

describe('CombatSpellPane / FieldSpellForm / CombatItemPanel integration', () => {
  it('stages lesser_restoration with chosen remove_condition on combat pane', async () => {
    const action: RulesetCombatAction = {
      type: 'cast_spell', label: 'Cast a spell', actor_id: 'player:u1',
      spells: [LR_SPELL], targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
    } as RulesetCombatAction
    const wrapper = mount(CombatSpellPane, {
      props: {
        gameKey: 'g1', stateVersion: 1, spellAction: action, currentActor: CASTER,
        tokens: [], grid: stubGrid(), busy: false,
        spellRef: LR_SPELL.spell_ref, castOriginId: '',
      },
      global: GLOBAL_I18N,
    })
    await flushPromises()
    const targetSelect = wrapper.find('[data-testid="spell-target-0"]')
    expect(targetSelect.exists()).toBe(true)
    await targetSelect.setValue('player:u2')
    await flushPromises()

    const rcSelect = wrapper.find('[data-testid="remove-condition-select"]')
    expect(rcSelect.exists()).toBe(true)
    await rcSelect.setValue('poisoned')
    await flushPromises()

    const castBtn = wrapper.findAll('button').find(b => b.text().includes('Cast Spell'))
    expect(castBtn).toBeTruthy()
    expect(castBtn!.attributes('disabled')).toBeUndefined()
    await castBtn!.trigger('click')
    const staged = wrapper.emitted('stage')?.[0]?.[0] as Record<string, unknown>
    expect(staged).toMatchObject({ spell_ref: 'spell:lesser_restoration', remove_condition: 'poisoned' })

    // Switch target to healthy ally (no removable condition): cannot stage.
    await targetSelect.setValue('player:u3')
    await flushPromises()
    expect(wrapper.find('[data-testid="remove-condition-empty"]').exists()).toBe(true)
    expect(castBtn!.attributes('disabled')).toBeDefined()
  })

  it('requires a held remove_condition on FieldSpellForm submit', async () => {
    const action: RulesetCombatAction = {
      type: 'cast_spell', label: 'Cast', actor_id: 'player:u1',
      spells: [LR_SPELL], targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
    } as RulesetCombatAction
    const wrapper = mount(FieldSpellForm, {
      props: {
        spellAction: action, selectedSpell: LR_SPELL,
        targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
        spellRef: LR_SPELL.spell_ref, targetId: 'player:u2', busy: false,
      },
      global: GLOBAL_I18N,
    })
    await flushPromises()
    const button = wrapper.find('button')
    expect(button.attributes('disabled')).toBeUndefined()
    await button.trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({
      type: 'cast_spell', spell_ref: 'spell:lesser_restoration', remove_condition: 'blinded',
    })

    await wrapper.setProps({ targetId: 'player:u3' })
    await flushPromises()
    expect(wrapper.find('button').attributes('disabled')).toBeDefined()
  })

  it('activates staff_of_healing lesser_restoration with remove_condition in CombatItemPanel', async () => {
    const action = {
      type: 'activate_item', actor_id: 'player:u1', label: 'Use item',
      targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
      items: [{
        item_ref: 'item:staff_of_healing', name: 'Staff of Healing', target: 'ally', charges: 5,
        spells: [{ spell: 'lesser_restoration', charge_cost: 2, remove_condition_choices: CHOICES }],
      }],
    } as unknown as RulesetCombatAction
    const wrapper = mount(CombatItemPanel, {
      props: { action, busy: false },
      global: GLOBAL_I18N,
    })
    await flushPromises()
    // Default target is u1 (no removable condition) -> disabled until u2 is chosen.
    expect(wrapper.find('button[disabled]').exists() || wrapper.findAll('button').find(b => b.text().includes('Activate'))?.attributes('disabled') !== undefined).toBe(true)
    await wrapper.find('#combat-dock-item-target').setValue('player:u2')
    await flushPromises()
    const rc = wrapper.find('[data-testid="remove-condition-select"]')
    expect(rc.exists()).toBe(true)
    await rc.setValue('poisoned')
    await flushPromises()

    const btn = wrapper.findAll('button').find(b => b.text().includes('Activate'))
    expect(btn).toBeTruthy()
    expect(btn!.attributes('disabled')).toBeUndefined()
    await btn!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toMatchObject({
      type: 'activate_item', spell: 'lesser_restoration', remove_condition: 'poisoned',
    })
  })

  it('clears remove_condition when switching from a removal item or spell to an ordinary one', async () => {
    const action = {
      type: 'activate_item', actor_id: 'player:u1', label: 'Use item',
      targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
      items: [
        {
          item_ref: 'item:staff_of_healing', item_target: 'inst:staff', name: 'Staff of Healing',
          target: 'ally', charges: 5,
          spells: [
            { spell: 'lesser_restoration', charge_cost: 2, remove_condition_choices: CHOICES },
            { spell: 'cure_wounds', charge_cost: 1 },
          ],
        },
        {
          item_ref: 'item:lantern', item_target: 'inst:lantern', name: 'Lantern',
          target: 'ally', charges: 1,
        },
      ],
    } as unknown as RulesetCombatAction
    const wrapper = mount(CombatItemPanel, {
      props: { action, busy: false },
      global: GLOBAL_I18N,
    })
    await flushPromises()
    await wrapper.find('#combat-dock-item-target').setValue('player:u2')
    await flushPromises()
    await wrapper.find('[data-testid="remove-condition-select"]').setValue('poisoned')
    await flushPromises()

    // Switch spell on the same item -> remove_condition omitted.
    const spellSelect = wrapper.find('[data-testid="item-spell-select"]')
    expect(spellSelect.exists()).toBe(true)
    await spellSelect.setValue('cure_wounds@0')
    await flushPromises()
    const btnSpell = wrapper.findAll('button').find(b => b.text().includes('Activate'))!
    await btnSpell.trigger('click')
    const stagedSpell = wrapper.emitted('stage')?.at(-1)?.[0] as Record<string, unknown>
    expect(stagedSpell.spell).toBe('cure_wounds')
    expect(stagedSpell).not.toHaveProperty('remove_condition')
    await spellSelect.setValue('lesser_restoration@0')
    await flushPromises()
    await wrapper.find('[data-testid="remove-condition-select"]').setValue('poisoned')
    await flushPromises()

    // Switch to ordinary magic item -> remove_condition must NOT leak.
    await wrapper.find('#combat-dock-item-select').setValue('inst:lantern')
    await flushPromises()
    const btn = wrapper.findAll('button').find(b => b.text().includes('Activate'))!
    expect(btn.attributes('disabled')).toBeUndefined()
    await btn.trigger('click')
    const staged = wrapper.emitted('stage')?.at(-1)?.[0] as Record<string, unknown>
    expect(staged.item_ref).toBe('inst:lantern')
    expect(staged).not.toHaveProperty('remove_condition')
  })

  it('passes remove_condition when Field or Item Wish duplicates lesser_restoration', async () => {
    const branches = [
      { id: 'duplicate_spell', route: 'duplicate_spell', max_spell_level: 8 },
    ]
    const wishSpell: RulesetCombatSpell = {
      spell_ref: 'spell:wish', name: 'Wish', level: 9, casting_time: 'Action',
      available_slot_levels: [9], adjudication: true, required_targets: false,
      branches, replicate_options: [LR_SPELL],
    }

    // Helper contract
    const s = { ...initialWishBranchState(), branch: 'duplicate_spell', replicateRef: LR_SPELL.spell_ref, targetId: 'player:u2' }
    expect(buildSimpleReplicate(s, LR_SPELL, 'player:u1')).toBeNull()
    expect(buildSimpleReplicate({ ...s, removeCondition: 'unconscious' }, LR_SPELL, 'player:u1')).toBeNull()
    expect(buildSimpleReplicate({ ...s, removeCondition: 'poisoned' }, LR_SPELL, 'player:u1')).toEqual({
      spell_ref: 'spell:lesser_restoration', target_id: 'player:u2', remove_condition: 'poisoned',
    })

    // Field Wish
    const fieldAction: RulesetCombatAction = {
      type: 'cast_spell', label: 'Cast', actor_id: 'player:u1',
      spells: [wishSpell], targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
    } as RulesetCombatAction
    const fieldWrapper = mount(FieldSpellForm, {
      props: {
        spellAction: fieldAction, selectedSpell: wishSpell,
        targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
        spellRef: wishSpell.spell_ref, targetId: '', busy: false,
      },
      global: GLOBAL_I18N,
    })
    await flushPromises()
    await fieldWrapper.find('[data-testid="wish-replicate-target-select"]').setValue('player:u2')
    await flushPromises()
    await fieldWrapper.find('[data-testid="remove-condition-select"]').setValue('poisoned')
    await flushPromises()
    const submitBtn = fieldWrapper.find('button')
    expect(submitBtn.attributes('disabled')).toBeUndefined()
    await submitBtn.trigger('click')
    expect(fieldWrapper.emitted('submit')?.at(-1)?.[0]).toMatchObject({
      type: 'cast_spell', spell_ref: 'spell:wish', branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:lesser_restoration', target_id: 'player:u2', remove_condition: 'poisoned' },
    })

    await fieldWrapper.find('[data-testid="wish-replicate-target-select"]').setValue('player:u3')
    await flushPromises()
    expect(submitBtn.attributes('disabled')).toBeDefined()
    fieldWrapper.unmount()

    // Item Wish
    const itemAction = {
      type: 'activate_item', actor_id: 'player:u1', label: 'Use item',
      targets: [CASTER, ALLY_POISONED, ALLY_HEALTHY],
      items: [{
        item_ref: 'item:ring', item_target: 'inst:ring', name: 'Ring of Three Wishes',
        charges: 3, spells: [{ spell: 'wish', charge_cost: 1, branches, replicate_options: [LR_SPELL] }],
      }],
    } as unknown as RulesetCombatAction
    const itemWrapper = mount(CombatItemPanel, {
      props: { action: itemAction, busy: false },
      global: GLOBAL_I18N,
    })
    await flushPromises()
    await itemWrapper.find('[data-testid="wish-replicate-target-select"]').setValue('player:u2')
    await flushPromises()
    await itemWrapper.find('[data-testid="remove-condition-select"]').setValue('blinded')
    await flushPromises()
    const activateBtn = itemWrapper.findAll('button').find(b => b.text().includes('Activate'))!
    expect(activateBtn.attributes('disabled')).toBeUndefined()
    await activateBtn.trigger('click')
    expect(itemWrapper.emitted('stage')?.at(-1)?.[0]).toMatchObject({
      type: 'activate_item', item_ref: 'inst:ring', spell: 'wish', branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:lesser_restoration', target_id: 'player:u2', remove_condition: 'blinded' },
    })

    await itemWrapper.find('[data-testid="wish-replicate-target-select"]').setValue('player:u3')
    await flushPromises()
    expect(activateBtn.attributes('disabled')).toBeDefined()
    itemWrapper.unmount()
  })
})
