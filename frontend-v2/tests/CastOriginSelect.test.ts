import { mount } from '@vue/test-utils'
import { nextTick, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../src/composables/useLocale', () => ({
  useLocale: () => ({
    locale: ref('en'),
    t: (key: string, params?: Record<string, unknown>) => (
      params ? `${key}:${JSON.stringify(params)}` : key
    ),
  }),
}))

import CastOriginSelect from '../src/features/rulesets/dnd2024/combat/hud/CastOriginSelect.vue'

const ALLY = {
  actor_id: 'player:ally', name: 'Ally', range_ft: 60, available: true, blocked_reason: '',
} as const

/**
 * S0-F42: the server projects `cast_spell.origins` only while a Gaze of Two
 * Minds link is active. The row lets the player cast from the caster or the
 * linked creature, keeps a blocked origin visible with the server's reason,
 * and never leaves a stale id selected.
 */
describe('cast origin select', () => {
  it('renders nothing while no origin is projected', () => {
    const wrapper = mount(CastOriginSelect, { props: { origins: [], modelValue: '' } })
    expect(wrapper.find('[data-testid="combat-cast-origin"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('offers the caster and the linked creature and emits the picked id', async () => {
    const wrapper = mount(CastOriginSelect, { props: { origins: [ALLY], modelValue: '' } })
    const select = wrapper.get('[data-testid="combat-cast-origin-select"]')
    const labels = select.findAll('option').map(option => option.text())
    expect(labels).toEqual(['dndCastOriginSelf', 'Ally'])
    expect(select.findAll('option').map(option => option.attributes('value'))).toEqual([
      '', 'player:ally',
    ])

    await select.setValue('player:ally')
    expect(wrapper.emitted('update:modelValue')).toEqual([['player:ally']])
    wrapper.unmount()
  })

  it('disables a blocked origin and shows the reason the server gave', () => {
    const blocked = {
      actor_id: 'player:ally', name: 'Ally', range_ft: 60, available: false,
      blocked_reason: 'the linked creature is more than 60 feet away',
    }
    const wrapper = mount(CastOriginSelect, { props: { origins: [blocked], modelValue: '' } })
    const option = wrapper.findAll('option')[1]!
    expect(option.attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-testid="combat-cast-origin-blocked"]').text()).toContain(
      'dndCastOriginBlocked:{"name":"Ally","reason":"the linked creature is more than 60 feet away"}',
    )
    wrapper.unmount()
  })

  it('returns to the caster when the picked origin becomes blocked', async () => {
    const wrapper = mount(CastOriginSelect, {
      props: { origins: [ALLY], modelValue: 'player:ally' },
    })
    await wrapper.setProps({
      origins: [{ ...ALLY, available: false, blocked_reason: 'the linked creature is not active' }],
    })
    await nextTick()
    expect(wrapper.emitted('update:modelValue')).toEqual([['']])
    wrapper.unmount()
  })

  it('returns to the caster when the link ends and no origin is projected', async () => {
    const wrapper = mount(CastOriginSelect, {
      props: { origins: [ALLY], modelValue: 'player:ally' },
    })
    await wrapper.setProps({ origins: [] })
    await nextTick()
    expect(wrapper.emitted('update:modelValue')).toEqual([['']])
    expect(wrapper.find('[data-testid="combat-cast-origin"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
