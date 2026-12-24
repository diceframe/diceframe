import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import FieldNarrativeReservations from '../FieldNarrativeReservations.vue'
import type { RulesetNarrativeReservation } from '@/features/rulesets/contracts/playContract'

const PENDING: RulesetNarrativeReservation = {
  reservation_id: 'nr_1',
  actor_id: 'player:ann',
  actor_name: 'Ann',
  spell_ref: 'spell:light',
  spell_name: 'Light',
  level: 0,
  slot_level: 0,
  ritual: false,
  status: 'pending',
  declarations: [{ kind: 'object', label: 'a lantern' }],
  auto_facts: {
    defaults: [{
      slot: 'scene.light_sources',
      target: 'declared',
      id: 'light',
      value: { label: 'Light', radius_ft: 20, level: 'bright' },
    }],
  },
  material_check: 'ok',
  description: 'You touch one Large or smaller object that is not worn or carried.',
  hint: 'GM hint: confirm the target object is not worn or carried.',
  casting_time: 'Action',
  range: 'Touch',
  duration: '1 hour',
  components: ['V', 'M'],
  actions: {
    confirm: {
      type: 'cast_spell', actor_id: 'player:ann', spell_ref: 'spell:light',
      slot_level: 0, ritual: false, narrative_stage: 'confirm', reservation_id: 'nr_1',
    },
    reject: {
      type: 'cast_spell', actor_id: 'player:ann', spell_ref: 'spell:light',
      narrative_stage: 'reject', reservation_id: 'nr_1',
    },
  },
}

describe('FieldNarrativeReservations', () => {
  it('gives the GM the spell text, hint, declarations and intent payloads', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mount(FieldNarrativeReservations, {
      global: { plugins: [i18n] },
      props: { reservations: [PENDING], isGm: true },
    })
    expect(wrapper.find('[data-testid="field-narrative-gm-card"]').text()).toContain('Light')
    expect(wrapper.find('[data-testid="field-narrative-spell-text"]').text())
      .toContain('You touch one Large or smaller object')
    expect(wrapper.find('[data-testid="field-narrative-hint"]').text())
      .toContain('GM hint')
    expect(wrapper.text()).toContain('a lantern')
    expect(wrapper.text()).toContain('20-foot bright light source')

    await wrapper.find('[data-testid="field-narrative-confirm"]').trigger('click')
    const confirmed = wrapper.emitted('submit')?.[0]?.[0]
    expect(confirmed).toEqual(PENDING.actions?.confirm)

    await wrapper.find('input').setValue('too dark here')
    await wrapper.find('[data-testid="field-narrative-reject"]').trigger('click')
    const rejected = wrapper.emitted('submit')?.[1]?.[0]
    expect(rejected).toMatchObject({
      narrative_stage: 'reject', reservation_id: 'nr_1', reason: 'too dark here',
    })
  })

  it('shows players their own status without the GM briefing', () => {
    i18n.global.locale.value = 'en'
    const rejected: RulesetNarrativeReservation = {
      ...PENDING,
      reservation_id: 'nr_2',
      status: 'rejected',
      reason: 'no material',
      actions: undefined,
      hint: undefined,
      description: undefined,
    }
    const wrapper = mount(FieldNarrativeReservations, {
      global: { plugins: [i18n] },
      props: { reservations: [rejected], isGm: false },
    })
    expect(wrapper.find('[data-testid="field-narrative-gm"]').exists()).toBe(false)
    const card = wrapper.find('[data-testid="field-narrative-card"]').text()
    expect(card).toContain('Rejected by GM')
    expect(card).toContain('no material')
    expect(card).not.toContain('GM hint')
  })
})
