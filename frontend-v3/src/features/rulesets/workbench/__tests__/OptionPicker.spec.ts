import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import OptionPicker from '../components/OptionPicker.vue'
import { useAppLocale } from '@/lib/i18n'
import { formatWorkbenchIssue } from '../errors'
import { nextSelection } from '../requirementView'
import { classSkillsRequirement, spellOptions } from './fixtures'
import type { PlanOption } from '../types.gen'

function threeOptions(): PlanOption[] {
  return [
    { ref: 'a', name: 'Alpha' },
    { ref: 'b', name: 'Beta' },
    { ref: 'c', name: 'Gamma' },
  ]
}

describe('OptionPicker', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders radio buttons with aria-checked and emits the chosen ref as an array', async () => {
    const wrapper = mount(OptionPicker, {
      props: { options: spellOptions(), modelValue: ['spell:light'], multiple: false },
    })
    const fireBolt = wrapper.find('[data-testid="option-spell:fire_bolt"]')
    expect(fireBolt.attributes('role')).toBe('radio')
    expect(fireBolt.attributes('aria-checked')).toBe('false')
    expect(wrapper.find('[data-testid="option-spell:light"]').attributes('aria-checked')).toBe('true')

    await fireBolt.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([['spell:fire_bolt']])
  })

  it('clears the selection when allowClear is set and the selected option is clicked again', async () => {
    const wrapper = mount(OptionPicker, {
      props: { options: spellOptions(), modelValue: ['spell:light'], multiple: false, allowClear: true },
    })
    await wrapper.find('[data-testid="option-spell:light"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([[]])

    const locked = mount(OptionPicker, {
      props: { options: spellOptions(), modelValue: ['spell:light'], multiple: false, allowClear: false },
    })
    await locked.find('[data-testid="option-spell:light"]').trigger('click')
    expect(locked.emitted('update:modelValue')).toBeUndefined()
  })

  it('toggles options on and off in multi-select mode', async () => {
    const wrapper = mount(OptionPicker, {
      props: { options: threeOptions(), modelValue: ['a'], multiple: true },
    })
    expect(wrapper.find('[data-testid="option-a"]').attributes('role')).toBe('checkbox')
    await wrapper.find('[data-testid="option-b"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([['a', 'b']])

    await wrapper.setProps({ modelValue: ['a', 'b'] })
    await wrapper.find('[data-testid="option-a"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[1]).toEqual([['b']])
  })

  it('disables unselected options at max and shows the at-max notice', async () => {
    const { t } = useAppLocale()
    const wrapper = mount(OptionPicker, {
      props: { options: threeOptions(), modelValue: ['a', 'b'], multiple: true, max: 2 },
    })
    expect(wrapper.find('[data-testid="option-at-max"]').text()).toBe(t('workbenchPicker.atMax', { max: 2 }))
    const gamma = wrapper.find('[data-testid="option-c"]')
    expect(gamma.attributes('disabled')).toBeDefined()
    expect(gamma.attributes('aria-disabled')).toBe('true')
    await gamma.trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()

    const alpha = wrapper.find('[data-testid="option-a"]')
    expect(alpha.attributes('disabled')).toBeUndefined()
    await alpha.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([['b']])
  })

  it('disables unavailable options and shows the formatted reason', async () => {
    const { t } = useAppLocale()
    const requirement = classSkillsRequirement()
    const wrapper = mount(OptionPicker, {
      props: { options: requirement.options ?? [], modelValue: [], multiple: true },
    })
    const blocked = wrapper.find('[data-testid="option-skill:sleight_of_hand"]')
    expect(blocked.attributes('disabled')).toBeDefined()
    expect(blocked.attributes('aria-disabled')).toBe('true')
    expect(blocked.find('[data-testid="option-unavailable"]').text()).toBe(
      formatWorkbenchIssue(t, requirement.options![3]!.unavailable_reasons![0]!),
    )
    await blocked.trigger('click')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()

    const noReason = mount(OptionPicker, {
      props: {
        options: [{ ref: 'x', name: 'X', available: false }],
        modelValue: [],
        multiple: false,
      },
    })
    expect(noReason.find('[data-testid="option-unavailable"]').text()).toBe(t('workbenchPicker.unavailable'))
  })

  it('shows recommended, default and automation badges', () => {
    const { t } = useAppLocale()
    const wrapper = mount(OptionPicker, {
      props: {
        options: spellOptions(),
        modelValue: [],
        multiple: true,
        recommended: ['spell:fire_bolt'],
        defaults: ['spell:mage_hand'],
      },
    })
    expect(wrapper.find('[data-testid="option-spell:fire_bolt"] [data-testid="option-recommended"]').text()).toBe(
      t('workbenchPicker.recommended'),
    )
    expect(wrapper.find('[data-testid="option-spell:mage_hand"] [data-testid="option-default"]').text()).toBe(
      t('workbenchPicker.default'),
    )
    expect(wrapper.find('[data-testid="option-spell:light"] [data-testid="option-automation"]').text()).toBe(
      t('workbenchAutomation.reference'),
    )
  })

  it('filters by name when searchable and shows the no-results notice', async () => {
    const { t } = useAppLocale()
    const wrapper = mount(OptionPicker, {
      props: { options: spellOptions(), modelValue: [], multiple: true, searchable: true },
    })
    const search = wrapper.find('[data-testid="option-search"]')
    expect(search.exists()).toBe(true)
    await search.setValue('light')
    expect(wrapper.findAll('li')).toHaveLength(1)
    expect(wrapper.find('[data-testid="option-spell:light"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="option-spell:fire_bolt"]').exists()).toBe(false)

    await search.setValue('no-such-spell')
    expect(wrapper.find('[data-testid="option-no-results"]').text()).toBe(t('workbenchPicker.noResults'))
  })

  it('emits inspect without changing the selection', async () => {
    const wrapper = mount(OptionPicker, {
      props: { options: spellOptions(), modelValue: ['spell:fire_bolt'], multiple: true },
    })
    await wrapper.find('[data-testid="option-inspect-spell:mage_hand"]').trigger('click')
    expect(wrapper.emitted('inspect')?.[0]?.[0]).toMatchObject({ ref: 'spell:mage_hand' })
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })

  it('blocks additions past the max in nextSelection and reports the reason', () => {
    expect(nextSelection('multi', ['a', 'b'], 'c', { max: 2 })).toEqual({
      value: ['a', 'b'],
      changed: false,
      blocked: 'max',
    })
    expect(nextSelection('multi', ['a', 'b'], 'a', { max: 2 })).toEqual({ value: ['b'], changed: true })
    expect(nextSelection('multi', ['a'], 'b', { max: 2 })).toEqual({ value: ['a', 'b'], changed: true })
    expect(nextSelection('single', 'a', 'a', { allowClear: true })).toEqual({ value: undefined, changed: true })
    expect(nextSelection('single', 'a', 'a')).toEqual({ value: 'a', changed: false })
    expect(nextSelection('single', 'a', 'b')).toEqual({ value: 'b', changed: true })
  })

  it('renders the selected count with count and max parameters', () => {
    const { t } = useAppLocale()
    const wrapper = mount(OptionPicker, {
      props: { options: threeOptions(), modelValue: ['a', 'b'], multiple: true, max: 3 },
    })
    expect(wrapper.find('[data-testid="option-selected-count"]').text()).toBe(
      t('workbenchPicker.selectedCount', { count: 2, max: 3 }),
    )
    const openMax = mount(OptionPicker, {
      props: { options: threeOptions(), modelValue: ['a'], multiple: true },
    })
    expect(openMax.find('[data-testid="option-selected-count"]').text()).toBe(
      t('workbenchPicker.selectedCount', { count: 1, max: '—' }),
    )
  })
})
