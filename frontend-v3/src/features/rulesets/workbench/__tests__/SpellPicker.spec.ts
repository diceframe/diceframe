import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import SpellPicker from '../components/SpellPicker.vue'
import { useAppLocale } from '@/lib/i18n'
import { spellOptions } from './fixtures'
import type { PlanOption } from '../types.gen'

describe('SpellPicker', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('shows the search box by default', () => {
    const wrapper = mount(SpellPicker, {
      props: { options: spellOptions(), modelValue: [], multiple: true },
    })
    expect(wrapper.find('[data-testid="option-search"]').exists()).toBe(true)
  })

  it('forwards modelValue and re-emits selection changes', async () => {
    const wrapper = mount(SpellPicker, {
      props: { options: spellOptions(), modelValue: ['spell:fire_bolt'], multiple: true },
    })
    expect(wrapper.find('[data-testid="option-spell:fire_bolt"]').attributes('aria-checked')).toBe('true')
    await wrapper.find('[data-testid="option-spell:mage_hand"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([['spell:fire_bolt', 'spell:mage_hand']])
  })

  it('renders a truncated first-paragraph description in the option meta slot', () => {
    const long = 'A'.repeat(200)
    const options: PlanOption[] = [
      { ref: 'spell:long', name: 'Long Spell', description: `${long}\n\nSecond paragraph.` },
      { ref: 'spell:short', name: 'Short Spell', description: 'Brief text.\n\nIgnored paragraph.' },
      { ref: 'spell:none', name: 'No Description' },
    ]
    const wrapper = mount(SpellPicker, { props: { options, modelValue: [], multiple: true } })
    const longSummary = wrapper.find('[data-testid="option-spell:long"] [data-testid="spell-summary"]').text()
    expect(longSummary.length).toBe(141)
    expect(longSummary.endsWith('…')).toBe(true)
    expect(longSummary).not.toContain('Second paragraph')

    const shortSummary = wrapper.find('[data-testid="option-spell:short"] [data-testid="spell-summary"]').text()
    expect(shortSummary).toBe('Brief text.')
    expect(wrapper.find('[data-testid="option-spell:none"] [data-testid="spell-summary"]').exists()).toBe(false)

    const hidden = mount(SpellPicker, {
      props: { options, modelValue: [], multiple: true, showMeta: false },
    })
    expect(hidden.find('[data-testid="spell-summary"]').exists()).toBe(false)
  })

  it('forwards inspect events', async () => {
    const wrapper = mount(SpellPicker, {
      props: { options: spellOptions(), modelValue: [], multiple: true },
    })
    await wrapper.find('[data-testid="option-inspect-spell:light"]').trigger('click')
    expect(wrapper.emitted('inspect')?.[0]?.[0]).toMatchObject({ ref: 'spell:light' })
  })
})
