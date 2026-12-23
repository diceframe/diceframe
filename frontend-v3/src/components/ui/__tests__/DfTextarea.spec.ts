import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DfTextarea from '../DfTextarea.vue'

describe('DfTextarea', () => {
  it('renders a single textarea root with model value, rows, placeholder and emits string updates', async () => {
    const wrapper = mount(DfTextarea, {
      props: {
        modelValue: 'hello',
        rows: 2,
        placeholder: 'Write a prompt',
      },
    })

    expect(wrapper.element.tagName).toBe('TEXTAREA')
    const textarea = wrapper.find('textarea')
    expect(textarea.attributes('rows')).toBe('2')
    expect(textarea.attributes('placeholder')).toBe('Write a prompt')
    expect((textarea.element as HTMLTextAreaElement).value).toBe('hello')

    await textarea.setValue('updated')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['updated'])
  })

  it('forwards id/name/aria attrs to the textarea and supports disabled/readonly', () => {
    const wrapper = mount(DfTextarea, {
      props: { modelValue: 'fixed', disabled: true, readonly: true, class: 'min-h-24' },
      attrs: {
        id: 'rules-textarea',
        name: 'rules',
        required: true,
        'aria-describedby': 'rules-hint',
        'aria-invalid': 'true',
        'aria-required': 'true',
      },
    })

    const textarea = wrapper.find('textarea')
    expect(textarea.attributes('id')).toBe('rules-textarea')
    expect(textarea.attributes('name')).toBe('rules')
    expect(textarea.attributes('required')).toBeDefined()
    expect(textarea.attributes('aria-describedby')).toBe('rules-hint')
    expect(textarea.attributes('aria-invalid')).toBe('true')
    expect(textarea.attributes('aria-required')).toBe('true')
    expect(textarea.attributes('disabled')).toBeDefined()
    expect(textarea.attributes('readonly')).toBeDefined()
    expect(textarea.classes()).toContain('min-h-24')
    expect(textarea.classes()).toContain('rounded-xl')
  })
})
