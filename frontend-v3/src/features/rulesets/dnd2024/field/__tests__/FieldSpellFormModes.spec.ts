import { describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { i18n } from '@/lib/i18n'
import FieldSpellForm from '../FieldSpellForm.vue'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatSpell,
} from '@/features/rulesets/contracts/playContract'

const ACTOR: RulesetCombatActor = {
  actor_id: 'player:u1', name: 'Mira', kind: 'player', side: 'party', hp: 40, max_hp: 40,
}

const PLANT_GROWTH: RulesetCombatSpell = {
  spell_ref: 'spell:plant_growth',
  name: 'Plant Growth',
  level: 3,
  casting_time: 'Action (Overgrowth) or 8 hours (Enrichment)',
  available_slot_levels: [3, 4],
  mode: 'adjudication',
  adjudication: true,
  needs_gm_reply: true,
  target_kind: 'object',
  required_targets: true,
  target_side: 'ally',
  target_count: 1,
  concentration: false,
  casting_time_modes: [
    { id: 'overgrowth', casting_time: 'Action', time_cost_seconds: 6 },
    { id: 'enrichment', casting_time: '8 hours', time_cost_seconds: 28800 },
  ],
}

const COMMUNE: RulesetCombatSpell = {
  ...PLANT_GROWTH,
  spell_ref: 'spell:commune',
  name: 'Commune',
  level: 5,
  available_slot_levels: [5],
  casting_time_modes: undefined,
}

function mountForm(spell: RulesetCombatSpell) {
  i18n.global.locale.value = 'zh-CN'
  const spellAction: RulesetCombatAction = {
    type: 'cast_spell',
    actor_id: 'player:u1',
    expected_version: 1,
    spells: [spell, COMMUNE],
    targets: [ACTOR],
  }
  return mount(FieldSpellForm, {
    global: { plugins: [i18n] },
    props: {
      spellAction,
      selectedSpell: spell,
      targets: [ACTOR],
      busy: false,
      spellRef: spell.spell_ref,
      targetId: '',
    },
  })
}

describe('FieldSpellForm casting time modes', () => {
  it('shows mode dropdown defaulting to overgrowth and submits chosen mode', async () => {
    const wrapper = mountForm(PLANT_GROWTH)
    await flushPromises()
    const modeSelect = wrapper.get('[data-testid="field-casting-time-mode"]')
    expect((modeSelect.element as HTMLSelectElement).value).toBe('overgrowth')

    await wrapper.get('input.h-8.text-xs').setValue('the mossy glade')
    const cast = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('rulesetExecuteAction')))!
    expect(cast.attributes('disabled')).toBeUndefined()
    await cast.trigger('click')
    expect(wrapper.emitted('submit')?.at(-1)?.[0]).toMatchObject({
      type: 'cast_spell',
      spell_ref: 'spell:plant_growth',
      slot_level: 3,
      casting_time_mode: 'overgrowth',
    })

    await modeSelect.setValue('enrichment')
    await cast.trigger('click')
    expect(wrapper.emitted('submit')?.at(-1)?.[0]).toMatchObject({
      spell_ref: 'spell:plant_growth',
      casting_time_mode: 'enrichment',
    })
    wrapper.unmount()
  })

  it('omits casting_time_mode for spells without declared modes', async () => {
    const wrapper = mountForm(COMMUNE)
    await flushPromises()
    expect(wrapper.find('[data-testid="field-casting-time-mode"]').exists()).toBe(false)
    await wrapper.get('input.h-8.text-xs').setValue('at the shrine')
    const cast = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('rulesetExecuteAction')))!
    await cast.trigger('click')
    const payload = wrapper.emitted('submit')?.at(-1)?.[0] as Record<string, unknown>
    expect(payload.spell_ref).toBe('spell:commune')
    expect('casting_time_mode' in payload).toBe(false)
    wrapper.unmount()
  })
})
