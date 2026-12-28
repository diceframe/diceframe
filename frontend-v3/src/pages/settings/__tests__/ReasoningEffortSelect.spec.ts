import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ReasoningEffortSelect from '../ReasoningEffortSelect.vue'
import { i18n, useAppLocale } from '@/lib/i18n'

function mountSelect(modelValue = '', apiFormat = '') {
  return mount(ReasoningEffortSelect, {
    props: { modelValue, apiFormat },
    global: { plugins: [i18n] },
  })
}

describe('ReasoningEffortSelect', () => {
  it('offers every preset plus a custom entry', async () => {
    useAppLocale().locale.value = 'zh-CN'
    const wrapper = mountSelect()
    const options = wrapper.findAll('option').map(option => option.attributes('value'))
    expect(options).toEqual(['', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', '__custom__'])
    expect(wrapper.text()).toContain('极低 (minimal)')
    expect(wrapper.text()).toContain('极高 (xhigh)')
    expect(wrapper.text()).toContain('最大 (max)')
    expect(wrapper.text()).toContain('自定义…')

    await wrapper.find('select').setValue('xhigh')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['xhigh'])
  })

  it('shows the custom input for a custom saved value, emits valid identifiers, and syncs on external revert', async () => {
    useAppLocale().locale.value = 'zh-CN'
    const wrapper = mountSelect('provider-deep')
    expect((wrapper.find('select').element as HTMLSelectElement).value).toBe('__custom__')
    const input = wrapper.find('input')
    expect((input.element as HTMLInputElement).value).toBe('provider-deep')

    await input.setValue('provider.deeper-2')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['provider.deeper-2'])
    await wrapper.setProps({ modelValue: 'provider.deeper-2' })

    // Simulate external revert (e.g., Discard button restoring previous custom value)
    await wrapper.setProps({ modelValue: 'provider-deep' })
    expect((wrapper.find('input').element as HTMLInputElement).value).toBe('provider-deep')
  })

  it('rejects off and invalid characters with inline error without emitting bogus empty value', async () => {
    useAppLocale().locale.value = 'zh-CN'
    const wrapper = mountSelect('provider-deep')
    await wrapper.find('input').setValue('off')
    expect(wrapper.text()).toContain('关闭思考请选')
    expect(wrapper.emitted('update:invalid')?.at(-1)).toEqual([true])
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()

    await wrapper.find('input').setValue('!bad value')
    expect(wrapper.text()).toContain('关闭思考请选')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })

  it('disables none and minimal presets and rejects them in custom input for Anthropic format', async () => {
    useAppLocale().locale.value = 'en'
    const wrapper = mountSelect('high', 'anthropic')
    const byVal = Object.fromEntries(
      wrapper.findAll('option').map(opt => [opt.attributes('value') || '', opt.attributes('disabled') !== undefined]),
    )
    expect(byVal.none).toBe(true)
    expect(byVal.minimal).toBe(true)
    expect(byVal.low).toBe(false)
    expect(byVal.high).toBe(false)
    expect(byVal.max).toBe(false)

    await wrapper.find('select').setValue('__custom__')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([''])
    await wrapper.find('input').setValue('NONE')
    expect(wrapper.emitted('update:invalid')?.at(-1)).toEqual([true])
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([''])
  })
})
